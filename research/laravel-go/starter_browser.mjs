/**
 * Browser mount and Inertia navigation probe for the disposable Laravel Go + Vue copy.
 * Loopback only. playwright-core does not download browsers: use a system Chrome or
 * Chromium through LUMIO_CHROME_PATH, or a Playwright channel through LUMIO_CHROME_CHANNEL.
 *
 *   node starter_browser.mjs http://127.0.0.1:PORT 0.3.0
 */
import { chromium } from 'playwright-core'

const [base, version] = process.argv.slice(2)
if (!base || !version) throw new Error('usage: node starter_browser.mjs <base-url> <version>')
const origin = new URL(base).origin
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) {
  throw new Error(`refusing non-loopback base URL: ${base}`)
}
const launchOptions = { headless: true }
if (process.env.LUMIO_CHROME_PATH) {
  launchOptions.executablePath = process.env.LUMIO_CHROME_PATH
} else {
  launchOptions.channel = process.env.LUMIO_CHROME_CHANNEL || 'chrome'
}
// Shorter than the Python fallback (180 s): the responsive Node process closes
// Chrome itself before Python resorts to the process-group signal.
const deadlineMs = Number(process.env.LUMIO_BROWSER_DEADLINE_MS || 150000)
const closeMs = Number(process.env.LUMIO_BROWSER_CLOSE_MS || 10000)

function assert(condition, message) {
  if (!condition) throw new Error(message)
}

async function withTimeout(promise, ms, message) {
  let timer
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error(message)), ms)
      }),
    ])
  } finally {
    clearTimeout(timer)
  }
}

async function open(browser) {
  const context = await browser.newContext()
  const page = await context.newPage()
  const errors = []
  const errorWaiters = new Set()
  const failedRequests = []
  const appRequests = []
  const recordError = (message) => {
    errors.push(message)
    for (const wake of [...errorWaiters]) wake()
  }
  page.on('pageerror', (error) => recordError(`pageerror: ${error.message}`))
  page.on('console', (message) => {
    if (message.type() !== 'error') return
    const location = message.location()?.url || ''
    if (/favicon/i.test(message.text()) || /favicon/i.test(location)) return
    recordError(`console: ${message.text()}`)
  })
  page.on('requestfailed', (request) => {
    if (new URL(request.url()).origin === origin) {
      failedRequests.push(`${request.method()} ${new URL(request.url()).pathname} ${request.failure()?.errorText}`)
    }
  })
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.origin !== origin) return
    appRequests.push({ path: url.pathname, type: request.resourceType(), inertia: request.headers()['x-inertia'] })
  })
  // sessionStorage survives a reload, unlike a per-document global. Inertia visits
  // must leave the count at 1; a full document load increments it to 2.
  await page.addInitScript(() => {
    try {
      const key = '__probeDocuments'
      const count = Number(sessionStorage.getItem(key) || '0') + 1
      sessionStorage.setItem(key, String(count))
      window.__probeDocuments = count
    } catch {
      window.__probeDocuments = 0
    }
  })
  // Wait for an already-observed or future error, bounded by the timeout.
  function waitForError(pattern, timeout = 5000) {
    return new Promise((resolve, reject) => {
      let timer
      const check = () => {
        const match = errors.find((error) => pattern.test(error))
        if (!match) return
        clearTimeout(timer)
        errorWaiters.delete(check)
        resolve(match)
      }
      timer = setTimeout(() => {
        errorWaiters.delete(check)
        reject(new Error(`no matching browser error within ${timeout} ms: ${errors.join(' | ') || 'none'}`))
      }, timeout)
      errorWaiters.add(check)
      check()
    })
  }
  return { context, page, errors, failedRequests, appRequests, waitForError }
}

async function mountedDocumentCount(page) {
  return page.evaluate(() => window.__probeDocuments)
}

async function main() {
  let browser
  try {
    browser = await chromium.launch(launchOptions)
  } catch (error) {
    throw new Error(
      `cannot launch browser (${error.message.split('\n')[0]}). ` +
        'Install Chrome/Chromium or set LUMIO_CHROME_PATH to a disposable executable.'
    )
  }

  const watchdog = setTimeout(async () => {
    console.error('FAIL browser: deadline exceeded')
    try {
      await withTimeout(browser.close(), closeMs, 'browser.close timed out')
    } catch (error) {
      console.error('FAIL browser:', error.message)
    }
    process.exit(1)
  }, deadlineMs)

  try {
    // Test-only hook: keep real Chrome open until the deadline closes it.
    if (process.env.LUMIO_BROWSER_HOLD) {
      const context = await browser.newContext()
      await context.newPage()
      await new Promise(() => {})
    }

    const main = await open(browser)
    try {
      // Mount: only Vue can create these elements; the served HTML contains just the page payload.
      const response = await main.page.goto(`${origin}/`, { waitUntil: 'load' })
      assert(response?.status() === 200, `GET / returned ${response?.status()}`)
      await main.page.locator('[data-probe="welcome"]').waitFor({ state: 'visible', timeout: 10000 })
      const rendered = (await main.page.locator('[data-probe-version]').innerText()).trim()
      assert(rendered === `Laravel ${version}`, `Welcome rendered ${JSON.stringify(rendered)}`)
      const initial = await main.page.evaluate(() => {
        const el = document.querySelector('script[data-page]')
        return el ? JSON.parse(el.textContent).component : null
      })
      assert(initial === 'Welcome', `initial page component is ${initial}`)
      assert((await main.page.locator('a[href="/probe"]').count()) === 1, 'probe link missing')
      assert((await mountedDocumentCount(main.page)) === 1, 'initial page did not load once')

      // Navigation: an Inertia visit replaces the component without reloading the document.
      main.appRequests.length = 0
      await Promise.all([
        main.page.waitForURL((url) => url.pathname === '/probe', { timeout: 10000 }),
        main.page.locator('a[href="/probe"]').click(),
      ])
      await main.page.locator('[data-probe="probe"]').waitFor({ state: 'visible', timeout: 10000 })
      assert((await main.page.locator('[data-probe="welcome"]').count()) === 0, 'Welcome stayed mounted')
      assert((await mountedDocumentCount(main.page)) === 1, 'link click reloaded the document')
      assert(
        main.appRequests.some((request) => request.path === '/probe' && request.inertia === 'true'),
        'navigation did not send an Inertia request'
      )

      // Return through the second Inertia link and confirm the first component remounts.
      main.appRequests.length = 0
      await Promise.all([
        main.page.waitForURL((url) => url.pathname === '/', { timeout: 10000 }),
        main.page.locator('a[href="/"]').click(),
      ])
      await main.page.locator('[data-probe="welcome"]').waitFor({ state: 'visible', timeout: 10000 })
      assert((await main.page.locator('[data-probe="probe"]').count()) === 0, 'Probe stayed mounted')
      assert((await mountedDocumentCount(main.page)) === 1, 'return navigation reloaded the document')
      assert(
        main.appRequests.some((request) => request.path === '/' && request.inertia === 'true'),
        'return navigation did not send an Inertia request'
      )

      // Self-check: a real document load must increment the same counter, or the
      // no-reload assertion above could pass without observing anything.
      await main.page.reload({ waitUntil: 'load' })
      await main.page.locator('[data-probe="welcome"]').waitFor({ state: 'visible', timeout: 10000 })
      assert((await mountedDocumentCount(main.page)) === 2, 'reload detector did not count a full load')
      assert(main.errors.length === 0, `browser errors: ${main.errors.join(' | ')}`)
      assert(main.failedRequests.length === 0, `failed requests: ${main.failedRequests.join(' | ')}`)
    } finally {
      await main.context.close()
    }

    // Negative control: the same harness must notice a component that never mounts.
    const broken = await open(browser)
    try {
      const response = await broken.page.goto(`${origin}/probe-broken`, { waitUntil: 'load' })
      assert(response?.status() === 200, `GET /probe-broken returned ${response?.status()}`)
      await broken.waitForError(/Unknown component|MissingProbe/i)
      assert((await broken.page.locator('[data-probe]').count()) === 0, 'broken component mounted')
    } finally {
      await broken.context.close()
    }

    console.log(
      'PASS browser: Vue mounted Welcome and Probe, two Inertia links kept one document, ' +
        'unknown component detected'
    )
  } finally {
    clearTimeout(watchdog)
    await withTimeout(browser.close(), closeMs, 'browser.close timed out')
  }
}

main().catch((error) => {
  console.error('FAIL browser:', error.message)
  process.exit(1)
})

/**
 * Real browser credential transport probe for TASK-29 research.
 *
 * Loopback only. Uses system Chrome through playwright-core loaded with
 * createRequire from LUMIO_PLAYWRIGHT_CORE; no browser download or new
 * dependency is performed. This is an isolated research fixture, not
 * production code.
 *
 *   node browser.mjs http://127.0.0.1:PORT
 *
 * Context and CSRF tokens are synthetic fixture-only bootstrap values embedded
 * in /probe meta tags (not production issuance). The transport invariant under
 * test is that the guest cookie, bearer access_token, and out-of-band proof
 * never appear in the DOM, document.cookie, sessionStorage/localStorage, URLs,
 * logs, or process output. Proofs are delivered only through the mode-0600
 * file named by the required LUMIO_PROOF_FILE variable (and sent only in the
 * identity.exchange JSON request body); access_token appears only in the
 * identity.exchange JSON response body. The guest cookie appears only at its
 * designated guest.start Set-Cookie issuance header. The legacy
 * GET /test/proof/<challenge_id> route is absent and is checked to stay a
 * generic 404 without echoing the proof.
 *
 * Scope limits: the consumed-challenge exchange check sends a fresh
 * Idempotency-Key, so it establishes denial after challenge consumption and
 * does not model same-key command replay/idempotency (covered by offline and
 * native fixtures; the HTTP probe checks key format only). The cross-origin
 * browser attempt check observes fetch rejection and unchanged proof/cookie
 * state; it cannot alone distinguish CORS rejection from server-side origin
 * denial, which raw HTTP tests assert with a 403 origin check.
 *
 * Output is restricted to fixed static PASS lines, a validated semver-like
 * `Chrome <version>` line, and fixed allowlisted FAIL category lines. No
 * exception text, response keys/values, header values, URLs, cookies, tokens,
 * or proofs are printed.
 */
import { createRequire } from 'node:module'
import { randomUUID } from 'node:crypto'
import { readFile, stat } from 'node:fs/promises'
import { createServer } from 'node:http'

const DEBUG_ENV_EXACT = new Set([
  'DEBUG',
  'PWDEBUG',
  'PWDEBUG_CONSOLE',
  'NODE_DEBUG',
  'NODE_OPTIONS',
  'NODE_V8_COVERAGE',
  'FORCE_COLOR',
  'NO_COLOR',
  'COLORTERM',
  'CLICOLOR',
  'CLICOLOR_FORCE',
])

function scrubDebugEnvironment() {
  for (const key of Object.keys(process.env)) {
    const upper = key.toUpperCase()
    if (DEBUG_ENV_EXACT.has(upper) || upper.startsWith('PLAYWRIGHT_')) {
      delete process.env[key]
    }
  }
}

scrubDebugEnvironment()

const FAILURE_LINES = Object.freeze({
  usage: 'FAIL browser: invalid invocation',
  playwright: 'FAIL browser: playwright core unavailable',
  launch: 'FAIL browser: browser launch failed',
  deadline: 'FAIL browser: deadline exceeded',
  assertion: 'FAIL browser: probe assertion failed',
  internal: 'FAIL browser: internal probe failure',
})

const PASS_LINES = Object.freeze({
  guest:
    'PASS guest.start 201 raw Set-Cookie host-only Secure HttpOnly SameSite=Lax; no-store; document.cookie hidden',
  csrf:
    'PASS csrf rejection registration.start 403 forbidden problem no-store no Set-Cookie; cookie jar unchanged',
  registration:
    'PASS registration.start 202 challenge no Set-Cookie no-store; cookie jar unchanged',
  proofFile:
    'PASS out-of-band proof file mode 0600, single canonical line; proof kept out of URL, HTML, and logs',
  proofRoute:
    'PASS GET /test/proof/<challenge_id> 404 generic problem no-store; proof absent from body and headers',
  crossOrigin:
    'PASS cross-origin browser attempt failed without effect (server-side origin 403 asserted in raw HTTP tests); proof file line count and content unchanged; cookie jar unchanged',
  exchange:
    'PASS identity.exchange 201 account/session ids, raw headers no Set-Cookie no-store; bearer token body-only; storage empty; URL unchanged',
  replay:
    'PASS consumed-challenge exchange denied 403 forbidden problem with fresh Idempotency-Key; command-key replay not modeled here; no-store; no access token or proof; cookie jar unchanged',
  expiry:
    'PASS expired lumio_guest cookie removed; registration.start without csrf 202 no-store',
  errors:
    'PASS no pageerror, console error, or failed loopback request observed',
  final: 'PASS browser transport probe passed',
})

const DEADLINE_MS = 40000
const CLOSE_MS = 8000
const EXPIRY_MARGIN_MS = 1200
const EXPIRY_WAIT_BOUND_MS = 15000
const CHROME_VERSION_RE = /^\d+\.\d+\.\d+(?:\.\d+)?$/
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const RFC3339_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/
const LOOPBACK_BASE_RE = /^http:\/\/127\.0\.0\.1:\d+$/
const EXPECTED_DENIAL_PATHS = new Set([
  '/api/v1/identity/registrations',
  '/api/v1/identity/exchanges',
])
const PROOF_PROBE_PATH_RE =
  /^\/test\/proof\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const EXPECTED_DENIAL_CONSOLE_RE =
  /^Failed to load resource: the server responded with a status of (401|403) \((Unauthorized|Forbidden)\)$/
const EXPECTED_PROOF_PROBE_CONSOLE_RE =
  /^Failed to load resource: the server responded with a status of 404 \(Not Found\)$/

class ProbeError extends Error {
  constructor(code = 'assertion') {
    super(code)
    this.code = Object.prototype.hasOwnProperty.call(FAILURE_LINES, code)
      ? code
      : 'internal'
  }
}

function printFailure(error) {
  const code =
    error instanceof ProbeError &&
    Object.prototype.hasOwnProperty.call(FAILURE_LINES, error.code)
      ? error.code
      : 'internal'
  console.error(FAILURE_LINES[code])
}

function assert(condition) {
  if (!condition) throw new ProbeError('assertion')
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function withTimeout(promise, ms, code = 'internal') {
  let timer
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new ProbeError(code)), ms)
      }),
    ])
  } finally {
    clearTimeout(timer)
  }
}

process.on('uncaughtException', () => {
  console.error(FAILURE_LINES.internal)
  process.exit(1)
})
process.on('unhandledRejection', () => {
  console.error(FAILURE_LINES.internal)
  process.exit(1)
})

function validateBase(value) {
  if (typeof value !== 'string' || !LOOPBACK_BASE_RE.test(value)) {
    throw new ProbeError('usage')
  }
  const port = Number(value.slice(value.lastIndexOf(':') + 1))
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new ProbeError('usage')
  }
  let parsed
  try {
    parsed = new URL(value)
  } catch {
    throw new ProbeError('usage')
  }
  if (
    parsed.protocol !== 'http:' ||
    parsed.hostname !== '127.0.0.1' ||
    parsed.origin !== value
  ) {
    throw new ProbeError('usage')
  }
  return value
}

function loadChromium() {
  const playwrightPath = process.env.LUMIO_PLAYWRIGHT_CORE
  if (typeof playwrightPath !== 'string' || playwrightPath.length === 0) {
    throw new ProbeError('playwright')
  }
  let playwright
  try {
    playwright = createRequire(import.meta.url)(
      process.env.LUMIO_PLAYWRIGHT_CORE
    )
  } catch {
    throw new ProbeError('playwright')
  }
  if (
    !playwright ||
    !playwright.chromium ||
    typeof playwright.chromium.launch !== 'function'
  ) {
    throw new ProbeError('playwright')
  }
  return playwright.chromium
}

function parseJson(response) {
  try {
    return JSON.parse(response.text)
  } catch {
    throw new ProbeError('assertion')
  }
}

function assertObject(body) {
  assert(
    body !== null && typeof body === 'object' && !Array.isArray(body)
  )
}

function assertExactKeys(body, expected) {
  assertObject(body)
  const actual = Object.keys(body).sort()
  const wanted = [...expected].sort()
  assert(
    actual.length === wanted.length &&
      actual.every((key, index) => key === wanted[index])
  )
}

function assertUuid(value) {
  assert(typeof value === 'string' && UUID_RE.test(value))
}

function assertRfc3339(value) {
  assert(
    typeof value === 'string' &&
      RFC3339_RE.test(value) &&
      Number.isFinite(Date.parse(value))
  )
}

function assertAbsent(text, secret) {
  if (typeof secret === 'string' && secret.length > 0) {
    assert(!text.includes(secret))
  }
}

function headerValuesFromArray(headersArray, name) {
  assert(Array.isArray(headersArray))
  const target = name.toLowerCase()
  return headersArray
    .filter((header) => String(header.name).toLowerCase() === target)
    .map((header) => String(header.value))
}

function assertSingleHeader(headersArray, name, expectedValue) {
  const values = headerValuesFromArray(headersArray, name)
  assert(values.length === 1 && values[0] === expectedValue)
}

function assertHeaderAbsent(headersArray, name) {
  assert(headerValuesFromArray(headersArray, name).length === 0)
}

function assertNoForbiddenHeaders(headersArray) {
  assertHeaderAbsent(headersArray, 'location')
  assertHeaderAbsent(headersArray, 'access-control-allow-origin')
  assertHeaderAbsent(headersArray, 'access-control-allow-credentials')
}

function assertNoSetCookie(response) {
  assert(Array.isArray(response.setCookies) && response.setCookies.length === 0)
  assert(headerValuesFromArray(response.headersArray, 'set-cookie').length === 0)
}

function assertHeadersAbsentSecrets(headersArray, secrets) {
  for (const header of headersArray) {
    const name = String(header.name)
    const value = String(header.value)
    for (const secret of secrets) {
      if (typeof secret === 'string' && secret.length > 0) {
        assert(!name.includes(secret))
        assert(!value.includes(secret))
      }
    }
  }
}

function assertProblem(response, allowedStatuses, expectedCodes) {
  assert(allowedStatuses.includes(response.status))
  assertSingleHeader(response.headersArray, 'cache-control', 'no-store')
  assertSingleHeader(
    response.headersArray,
    'content-type',
    'application/problem+json'
  )
  assertNoSetCookie(response)
  assertNoForbiddenHeaders(response.headersArray)
  const body = parseJson(response)
  assertExactKeys(body, ['code', 'message', 'correlation_id'])
  assert(typeof body.code === 'string' && body.code.length > 0)
  if (expectedCodes && expectedCodes[response.status]) {
    assert(body.code === expectedCodes[response.status])
  }
  assert(typeof body.message === 'string' && body.message.length > 0)
  assertUuid(body.correlation_id)
  return body
}

function parseSetCookie(raw) {
  assert(typeof raw === 'string' && raw.length > 0 && raw.length <= 4096)
  const parts = raw.split(';').map((part) => part.trim())
  const pair = parts[0]
  const separator = pair.indexOf('=')
  assert(separator > 0)
  const name = pair.slice(0, separator)
  const value = pair.slice(separator + 1)
  const attrs = new Map()
  for (const part of parts.slice(1)) {
    assert(part.length > 0)
    const attrSeparator = part.indexOf('=')
    if (attrSeparator === -1) {
      const key = part.toLowerCase()
      assert(!attrs.has(key))
      attrs.set(key, true)
    } else {
      const key = part.slice(0, attrSeparator).toLowerCase()
      const attrValue = part.slice(attrSeparator + 1)
      assert(key.length > 0 && !attrs.has(key))
      attrs.set(key, attrValue)
    }
  }
  return { name, value, attrs }
}

function assertRawGuestSetCookie(raw, expectedValue, serverExpiresAt) {
  const parsed = parseSetCookie(raw)
  assert(parsed.name === 'lumio_guest')
  assert(parsed.value.length > 0)
  assert(parsed.value === expectedValue)
  const attrNames = [...parsed.attrs.keys()].sort().join(',')
  const expectedAttrNames = [
    'expires',
    'httponly',
    'max-age',
    'path',
    'samesite',
    'secure',
  ]
    .sort()
    .join(',')
  assert(attrNames === expectedAttrNames)
  assert(!parsed.attrs.has('domain'))
  assert(parsed.attrs.get('path') === '/')
  assert(parsed.attrs.get('secure') === true)
  assert(parsed.attrs.get('httponly') === true)
  assert(parsed.attrs.get('samesite') === 'Lax')
  const maxAge = parsed.attrs.get('max-age')
  assert(typeof maxAge === 'string' && /^[1-9][0-9]*$/.test(maxAge))
  const maxAgeNumber = Number(maxAge)
  assert(
    Number.isInteger(maxAgeNumber) &&
      maxAgeNumber >= 1 &&
      maxAgeNumber <= 3600
  )
  const expires = parsed.attrs.get('expires')
  assert(
    typeof expires === 'string' &&
      /^[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT$/.test(
        expires
      )
  )
  const expiresMs = Date.parse(expires)
  assert(Number.isFinite(expiresMs))
  assert(new Date(expiresMs).toUTCString() === expires)
  const serverExpiryMs = Date.parse(serverExpiresAt)
  assert(Number.isFinite(serverExpiryMs))
  assert(Math.abs(expiresMs - serverExpiryMs) <= 2000)
}

function cookieSignature(cookies) {
  return cookies
    .map((cookie) =>
      [
        cookie.name,
        cookie.value,
        cookie.domain,
        cookie.path,
        cookie.expires,
        cookie.httpOnly,
        cookie.secure,
        cookie.sameSite,
      ].join('\u0000')
    )
    .sort()
    .join('\u0001')
}

function assertOnlyGuestCookie(cookies) {
  assert(
    Array.isArray(cookies) &&
      cookies.length === 1 &&
      cookies[0].name === 'lumio_guest'
  )
}

function assertGuestCookieAttributes(cookie, expiresAt) {
  assert(typeof cookie.value === 'string' && cookie.value.length > 0)
  assert(cookie.domain === '127.0.0.1')
  assert(!cookie.domain.startsWith('.'))
  assert(cookie.path === '/')
  assert(cookie.httpOnly === true)
  assert(cookie.secure === true)
  assert(
    typeof cookie.sameSite === 'string' &&
      cookie.sameSite.toLowerCase() === 'lax'
  )
  assert(
    typeof cookie.expires === 'number' &&
      Number.isFinite(cookie.expires) &&
      cookie.expires > 0
  )
  const serverExpiryMs = Date.parse(expiresAt)
  assert(Number.isFinite(serverExpiryMs))
  assert(Math.abs(cookie.expires * 1000 - serverExpiryMs) <= 2000)
}

async function readTokens(page) {
  return page.evaluate(() => {
    const read = (name) => {
      const element = document.querySelector(`meta[name="${name}"]`)
      return element ? element.getAttribute('content') || '' : ''
    }
    return {
      context: read('lumio-context-token'),
      csrf: read('lumio-csrf-token'),
    }
  })
}

async function readDocumentCookie(page) {
  return page.evaluate(() => document.cookie)
}

async function readStorageCounts(page) {
  return page.evaluate(() => ({
    local: localStorage.length,
    session: sessionStorage.length,
  }))
}

function responseCapture(page, base, method, path) {
  return page
    .waitForResponse(
      (response) => {
        try {
          const url = new URL(response.url())
          return (
            response.request().method() === method &&
            url.origin === base &&
            url.pathname === path &&
            url.search === ''
          )
        } catch {
          return false
        }
      },
      { timeout: 10000 }
    )
    .catch(() => null)
}

async function responseHeaderDetails(response) {
  assert(response !== null)
  const headersArray = await response.headersArray()
  const setCookies = await response.headerValues('set-cookie')
  return { headersArray, setCookies }
}

async function browserFetch(page, base, path, headers, body) {
  const responsePromise = responseCapture(page, base, 'POST', path)
  const result = await page.evaluate(
    async ({ path, headers, body }) => {
      const response = await fetch(path, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
        cache: 'no-store',
        credentials: 'same-origin',
        redirect: 'error',
      })
      const text = await response.text()
      return { status: response.status, text }
    },
    { path, headers, body }
  )
  const response = await responsePromise
  const details = await responseHeaderDetails(response)
  return {
    status: result.status,
    text: result.text,
    headersArray: details.headersArray,
    setCookies: details.setCookies,
  }
}

async function browserGet(page, base, path) {
  const responsePromise = responseCapture(page, base, 'GET', path)
  const result = await page.evaluate(
    async ({ path }) => {
      const response = await fetch(path, {
        method: 'GET',
        cache: 'no-store',
        credentials: 'same-origin',
        redirect: 'error',
      })
      const text = await response.text()
      return { status: response.status, text }
    },
    { path }
  )
  const response = await responsePromise
  const details = await responseHeaderDetails(response)
  return {
    status: result.status,
    text: result.text,
    headersArray: details.headersArray,
    setCookies: details.setCookies,
  }
}

async function readProofFileAfterRegistration(proofFile, challengeId) {
  let info
  try {
    info = await stat(proofFile)
  } catch {
    throw new ProbeError('assertion')
  }
  assert(info.isFile())
  assert((info.mode & 0o777) === 0o600)
  let content
  try {
    content = await readFile(proofFile, 'utf8')
  } catch {
    throw new ProbeError('assertion')
  }
  assert(content.endsWith('\n'))
  assert(!content.includes('\r'))
  const lines = content.slice(0, -1).split('\n')
  assert(lines.length === 1)
  const line = lines[0]
  const separator = line.indexOf(' ')
  assert(separator > 0)
  assert(line.slice(0, separator) === challengeId)
  const proof = line.slice(separator + 1)
  assert(/^[\x21-\x7e]{1,2048}$/.test(proof))
  return proof
}

async function readProofBytes(proofFile) {
  try {
    return await readFile(proofFile)
  } catch {
    throw new ProbeError('assertion')
  }
}

function proofLineCount(buffer) {
  const text = buffer.toString('utf8')
  if (!text.endsWith('\n') || text.includes('\r')) return -1
  return text.slice(0, -1).split('\n').length
}

function isUnexpectedConsoleError(message, base) {
  if (message.type() !== 'error') return false
  const text = String(message.text() || '')
  const locationUrl = String(message.location()?.url || '')
  if (/favicon/i.test(text) || /favicon/i.test(locationUrl)) return false
  let pathname = ''
  try {
    const url = new URL(locationUrl)
    if (url.origin === base) pathname = url.pathname
  } catch {
    pathname = ''
  }
  // Chrome automatically logs a console error for non-2xx fetch responses.
  // Ignore only the deliberately expected denials and absent-proof-route 404.
  if (
    (EXPECTED_DENIAL_PATHS.has(pathname) &&
      EXPECTED_DENIAL_CONSOLE_RE.test(text)) ||
    (PROOF_PROBE_PATH_RE.test(pathname) &&
      EXPECTED_PROOF_PROBE_CONSOLE_RE.test(text))
  ) {
    return false
  }
  return true
}

function isFailedLoopbackRequest(request, base) {
  let url
  try {
    url = new URL(request.url())
  } catch {
    return false
  }
  return url.origin === base
}

async function startUntrustedOriginServer() {
  const server = createServer((request, response) => {
    let path = ''
    try {
      path = new URL(request.url || '/', 'http://127.0.0.1').pathname
    } catch {
      path = ''
    }
    if (request.method === 'GET' && path === '/') {
      const body =
        '<!doctype html><html lang="en"><head><meta charset="utf-8">' +
        '<title>untrusted origin</title></head>' +
        '<body>untrusted origin</body></html>'
      response.writeHead(200, {
        'Content-Type': 'text/html; charset=utf-8',
        'Content-Length': String(Buffer.byteLength(body)),
        'Cache-Control': 'no-store',
      })
      response.end(body)
      return
    }
    if (request.method === 'GET' && path === '/favicon.ico') {
      response.writeHead(204, { 'Cache-Control': 'no-store' })
      response.end()
      return
    }
    const body = '{}'
    response.writeHead(404, {
      'Content-Type': 'application/json',
      'Content-Length': String(Buffer.byteLength(body)),
      'Cache-Control': 'no-store',
    })
    response.end(body)
  })
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => resolve())
  })
  const address = server.address()
  assert(
    address &&
      typeof address === 'object' &&
      address.address === '127.0.0.1' &&
      Number.isInteger(address.port) &&
      address.port >= 1 &&
      address.port <= 65535
  )
  return {
    base: `http://127.0.0.1:${address.port}`,
    close: async () => {
      await withTimeout(
        new Promise((resolve) => {
          server.close(() => resolve())
          if (typeof server.closeAllConnections === 'function') {
            server.closeAllConnections()
          }
        }),
        3000,
        'internal'
      )
    },
  }
}

async function runFlow(browser, base, proofFile) {
  const context = await browser.newContext()
  try {
    const page = await context.newPage()
    let pageErrorCount = 0
    let consoleErrorCount = 0
    let failedLoopbackCount = 0

    page.on('pageerror', () => {
      pageErrorCount += 1
    })
    page.on('console', (message) => {
      if (isUnexpectedConsoleError(message, base)) consoleErrorCount += 1
    })
    page.on('requestfailed', (request) => {
      if (isFailedLoopbackRequest(request, base)) failedLoopbackCount += 1
    })

    const probeResponse = await page.goto(`${base}/probe`, {
      waitUntil: 'load',
      timeout: 10000,
    })
    assert(probeResponse?.status() === 200)
    assert(page.url() === `${base}/probe`)
    let tokens = await readTokens(page)
    assert(tokens.context.length > 0)
    assert(tokens.csrf.length > 0)

    // 1. guest.start: raw browser response headers and cookie behavior.
    const guestResponse = await browserFetch(
      page,
      base,
      '/api/v1/identity/guests',
      {
        'Content-Type': 'application/json',
        'X-Lumio-Context': tokens.context,
        'Idempotency-Key': randomUUID(),
      },
      {}
    )
    assert(guestResponse.status === 201)
    assertSingleHeader(guestResponse.headersArray, 'cache-control', 'no-store')
    assertSingleHeader(guestResponse.headersArray, 'content-type', 'application/json')
    assertNoForbiddenHeaders(guestResponse.headersArray)
    assert(guestResponse.setCookies.length === 1)
    const guestSetCookieHeaders = headerValuesFromArray(
      guestResponse.headersArray,
      'set-cookie'
    )
    assert(guestSetCookieHeaders.length === 1)
    assert(guestSetCookieHeaders[0] === guestResponse.setCookies[0])
    const rawGuestSetCookie = guestSetCookieHeaders[0]
    const guestBody = parseJson(guestResponse)
    assertExactKeys(guestBody, ['expires_at'])
    assertRfc3339(guestBody.expires_at)
    let cookies = await context.cookies(base)
    assertOnlyGuestCookie(cookies)
    const guestCookie = cookies[0]
    assertGuestCookieAttributes(guestCookie, guestBody.expires_at)
    const guestValue = guestCookie.value
    const guestSignature = cookieSignature(cookies)
    const guestExpiresMs = Date.parse(guestBody.expires_at)
    assertRawGuestSetCookie(rawGuestSetCookie, guestValue, guestBody.expires_at)
    assertAbsent(guestResponse.text, guestValue)
    assertHeadersAbsentSecrets(
      guestResponse.headersArray.filter(
        (header) => String(header.name).toLowerCase() !== 'set-cookie'
      ),
      [guestValue]
    )
    const documentCookieAfterGuest = await readDocumentCookie(page)
    assert(!documentCookieAfterGuest.includes('lumio_guest'))
    assertAbsent(documentCookieAfterGuest, guestValue)
    console.log(PASS_LINES.guest)

    // 2. Negative CSRF: cookie is presented automatically, no X-CSRF-Token.
    const badCsrfResponse = await browserFetch(
      page,
      base,
      '/api/v1/identity/registrations',
      {
        'Content-Type': 'application/json',
        'X-Lumio-Context': tokens.context,
        'Idempotency-Key': randomUUID(),
      },
      { method: 'email', email: 'alice@example.test' }
    )
    assertProblem(badCsrfResponse, [403], { 403: 'forbidden' })
    assertAbsent(badCsrfResponse.text, guestValue)
    assertHeadersAbsentSecrets(badCsrfResponse.headersArray, [guestValue])
    const cookiesAfterBadCsrf = await context.cookies(base)
    assertOnlyGuestCookie(cookiesAfterBadCsrf)
    assert(cookieSignature(cookiesAfterBadCsrf) === guestSignature)
    console.log(PASS_LINES.csrf)

    // 3. Valid registration.start with cookie, CSRF, context, and fresh key.
    const registrationResponse = await browserFetch(
      page,
      base,
      '/api/v1/identity/registrations',
      {
        'Content-Type': 'application/json',
        'X-Lumio-Context': tokens.context,
        'X-CSRF-Token': tokens.csrf,
        'Idempotency-Key': randomUUID(),
      },
      { method: 'email', email: 'alice@example.test' }
    )
    assert(registrationResponse.status === 202)
    assertSingleHeader(
      registrationResponse.headersArray,
      'cache-control',
      'no-store'
    )
    assertSingleHeader(
      registrationResponse.headersArray,
      'content-type',
      'application/json'
    )
    assertNoSetCookie(registrationResponse)
    assertNoForbiddenHeaders(registrationResponse.headersArray)
    const registrationBody = parseJson(registrationResponse)
    assertExactKeys(registrationBody, ['challenge_id', 'expires_at'])
    assertUuid(registrationBody.challenge_id)
    assertRfc3339(registrationBody.expires_at)
    const challengeId = registrationBody.challenge_id
    const cookiesAfterRegistration = await context.cookies(base)
    assertOnlyGuestCookie(cookiesAfterRegistration)
    assert(cookieSignature(cookiesAfterRegistration) === guestSignature)
    assertAbsent(registrationResponse.text, guestValue)
    console.log(PASS_LINES.registration)

    // 4. Out-of-band proof file: mode 0600, one canonical line, not in URLs.
    const proof = await readProofFileAfterRegistration(proofFile, challengeId)
    console.log(PASS_LINES.proofFile)

    // 4b. The legacy HTTP proof route must stay absent and leak nothing.
    const proofProbeResponse = await browserGet(
      page,
      base,
      `/test/proof/${challengeId}`
    )
    assertProblem(proofProbeResponse, [404], { 404: 'not_found' })
    assertAbsent(proofProbeResponse.text, proof)
    assertHeadersAbsentSecrets(proofProbeResponse.headersArray, [proof])
    const cookiesAfterProofProbe = await context.cookies(base)
    assertOnlyGuestCookie(cookiesAfterProofProbe)
    assert(cookieSignature(cookiesAfterProofProbe) === guestSignature)
    console.log(PASS_LINES.proofRoute)

    // 4c. A cross-origin browser attempt with shared host cookies must fail
    // without effect. Server-side origin 403 enforcement is asserted by raw
    // HTTP tests; this browser check observes fetch rejection and unchanged
    // proof file/cookie state and cannot alone separate CORS from origin denial.
    const proofBeforeCrossOrigin = await readProofBytes(proofFile)
    assert(proofLineCount(proofBeforeCrossOrigin) === 1)
    const cookiesBeforeCrossOrigin = await context.cookies(base)
    assertOnlyGuestCookie(cookiesBeforeCrossOrigin)
    assert(cookieSignature(cookiesBeforeCrossOrigin) === guestSignature)
    const untrusted = await startUntrustedOriginServer()
    assert(untrusted.base !== base)
    try {
      const untrustedPage = await context.newPage()
      try {
        const untrustedDocument = await untrustedPage.goto(
          `${untrusted.base}/`,
          { waitUntil: 'load', timeout: 10000 }
        )
        assert(untrustedDocument?.status() === 200)
        assert(untrustedPage.url() === `${untrusted.base}/`)
        const crossOriginAttempt = await untrustedPage.evaluate(
          async ({ url, headers, body }) => {
            try {
              await fetch(url, {
                method: 'POST',
                headers,
                body: JSON.stringify(body),
                credentials: 'include',
                cache: 'no-store',
                redirect: 'error',
              })
              return { rejected: false, typeError: false }
            } catch (error) {
              return {
                rejected: true,
                typeError: error instanceof TypeError,
              }
            }
          },
          {
            url: `${base}/api/v1/identity/registrations`,
            headers: {
              'Content-Type': 'application/json',
              'X-Lumio-Context': tokens.context,
              'X-CSRF-Token': tokens.csrf,
              'Idempotency-Key': randomUUID(),
            },
            body: { method: 'email', email: 'mallory@example.test' },
          }
        )
        assert(crossOriginAttempt?.rejected === true)
        assert(crossOriginAttempt?.typeError === true)
      } finally {
        await untrustedPage.close()
      }
    } finally {
      await untrusted.close()
    }
    const proofAfterCrossOrigin = await readProofBytes(proofFile)
    assert(proofLineCount(proofAfterCrossOrigin) === 1)
    assert(proofAfterCrossOrigin.equals(proofBeforeCrossOrigin))
    const cookiesAfterCrossOrigin = await context.cookies(base)
    assertOnlyGuestCookie(cookiesAfterCrossOrigin)
    assert(cookieSignature(cookiesAfterCrossOrigin) === guestSignature)
    console.log(PASS_LINES.crossOrigin)

    // 5. Valid identity.exchange in the browser; cookie is sent automatically.
    const urlBeforeExchange = page.url()
    assert(urlBeforeExchange === `${base}/probe`)
    const exchangeResponse = await browserFetch(
      page,
      base,
      '/api/v1/identity/exchanges',
      {
        'Content-Type': 'application/json',
        'X-Lumio-Context': tokens.context,
        'X-CSRF-Token': tokens.csrf,
        'Idempotency-Key': randomUUID(),
      },
      { challenge_id: challengeId, proof }
    )
    assert(exchangeResponse.status === 201)
    assertSingleHeader(exchangeResponse.headersArray, 'cache-control', 'no-store')
    assertSingleHeader(
      exchangeResponse.headersArray,
      'content-type',
      'application/json'
    )
    assertNoSetCookie(exchangeResponse)
    assertNoForbiddenHeaders(exchangeResponse.headersArray)
    const exchangeBody = parseJson(exchangeResponse)
    assertExactKeys(exchangeBody, [
      'account_id',
      'session_id',
      'access_token',
      'expires_at',
    ])
    assertUuid(exchangeBody.account_id)
    assertUuid(exchangeBody.session_id)
    assert(
      typeof exchangeBody.access_token === 'string' &&
        exchangeBody.access_token.length >= 1 &&
        exchangeBody.access_token.length <= 4096
    )
    assertRfc3339(exchangeBody.expires_at)
    const accessToken = exchangeBody.access_token
    assertAbsent(exchangeResponse.text, proof)
    assertAbsent(exchangeResponse.text, guestValue)
    assertHeadersAbsentSecrets(exchangeResponse.headersArray, [
      proof,
      guestValue,
      accessToken,
    ])
    assert(accessToken !== proof)
    assert(accessToken !== guestValue)
    assert(page.url() === urlBeforeExchange)

    const cookiesAfterExchange = await context.cookies(base)
    assertOnlyGuestCookie(cookiesAfterExchange)
    assert(cookieSignature(cookiesAfterExchange) === guestSignature)
    const documentCookieAfterExchange = await readDocumentCookie(page)
    assert(documentCookieAfterExchange === '')
    const storageCounts = await readStorageCounts(page)
    assert(storageCounts.local === 0)
    assert(storageCounts.session === 0)
    const pageHtml = await page.evaluate(
      () => document.documentElement.outerHTML
    )
    assert(!pageHtml.includes(proof))
    assert(!pageHtml.includes(accessToken))
    assert(!pageHtml.includes(guestValue))
    console.log(PASS_LINES.exchange)

    // 6. Consumed-challenge exchange denial with a fresh Idempotency-Key.
    // This proves challenge consumption denial, not same-key command-key replay
    // semantics (those are not modeled by this browser probe).
    const replayResponse = await browserFetch(
      page,
      base,
      '/api/v1/identity/exchanges',
      {
        'Content-Type': 'application/json',
        'X-Lumio-Context': tokens.context,
        'X-CSRF-Token': tokens.csrf,
        'Idempotency-Key': randomUUID(),
      },
      { challenge_id: challengeId, proof }
    )
    assertProblem(replayResponse, [403], { 403: 'forbidden' })
    assertAbsent(replayResponse.text, accessToken)
    assertAbsent(replayResponse.text, proof)
    assertAbsent(replayResponse.text, guestValue)
    assertHeadersAbsentSecrets(replayResponse.headersArray, [
      accessToken,
      proof,
      guestValue,
    ])
    const cookiesAfterReplay = await context.cookies(base)
    assertOnlyGuestCookie(cookiesAfterReplay)
    assert(cookieSignature(cookiesAfterReplay) === guestSignature)
    const documentCookieAfterReplay = await readDocumentCookie(page)
    assert(documentCookieAfterReplay === '')
    console.log(PASS_LINES.replay)

    // 7. Real wall-clock expiry: browser must stop sending the guest cookie.
    const expiryTarget = guestExpiresMs + EXPIRY_MARGIN_MS
    const waitStart = Date.now()
    assert(expiryTarget - waitStart <= EXPIRY_WAIT_BOUND_MS)
    while (Date.now() <= expiryTarget) {
      if (Date.now() - waitStart > EXPIRY_WAIT_BOUND_MS) {
        throw new ProbeError('assertion')
      }
      const remaining = expiryTarget - Date.now()
      await sleep(Math.max(1, Math.min(remaining + 5, 200)))
    }
    const reloadResponse = await page.reload({
      waitUntil: 'load',
      timeout: 10000,
    })
    assert(reloadResponse?.status() === 200)
    assert(page.url() === `${base}/probe`)
    tokens = await readTokens(page)
    assert(tokens.context.length > 0)
    assert(tokens.csrf.length > 0)
    const cookiesAfterExpiry = await context.cookies(base)
    assert(!cookiesAfterExpiry.some((cookie) => cookie.name === 'lumio_guest'))
    const documentCookieAfterExpiry = await readDocumentCookie(page)
    assert(documentCookieAfterExpiry === '')
    const bobResponse = await browserFetch(
      page,
      base,
      '/api/v1/identity/registrations',
      {
        'Content-Type': 'application/json',
        'X-Lumio-Context': tokens.context,
        'Idempotency-Key': randomUUID(),
      },
      { method: 'email', email: 'bob@example.test' }
    )
    assert(bobResponse.status === 202)
    assertSingleHeader(bobResponse.headersArray, 'cache-control', 'no-store')
    assertSingleHeader(
      bobResponse.headersArray,
      'content-type',
      'application/json'
    )
    assertNoSetCookie(bobResponse)
    assertNoForbiddenHeaders(bobResponse.headersArray)
    const bobBody = parseJson(bobResponse)
    assertExactKeys(bobBody, ['challenge_id', 'expires_at'])
    assertUuid(bobBody.challenge_id)
    assertRfc3339(bobBody.expires_at)
    assertAbsent(bobResponse.text, guestValue)
    const cookiesAfterBob = await context.cookies(base)
    assert(!cookiesAfterBob.some((cookie) => cookie.name === 'lumio_guest'))
    console.log(PASS_LINES.expiry)

    await sleep(150)
    assert(pageErrorCount === 0)
    assert(consoleErrorCount === 0)
    assert(failedLoopbackCount === 0)
    console.log(PASS_LINES.errors)
  } finally {
    await context.close()
  }
}

async function main() {
  const base = validateBase(process.argv[2])
  const proofFile = process.env.LUMIO_PROOF_FILE
  if (typeof proofFile !== 'string' || proofFile.length === 0) {
    throw new ProbeError('usage')
  }
  const chromium = loadChromium()

  const launchOptions = { headless: true }
  if (process.env.LUMIO_CHROME_PATH) {
    launchOptions.executablePath = process.env.LUMIO_CHROME_PATH
  } else {
    launchOptions.channel = process.env.LUMIO_CHROME_CHANNEL || 'chrome'
  }

  let browser
  let watchdog
  let failure = null
  try {
    try {
      browser = await chromium.launch(launchOptions)
    } catch {
      throw new ProbeError('launch')
    }
    const version =
      typeof browser.version === 'function' ? browser.version() : ''
    assert(
      typeof version === 'string' && CHROME_VERSION_RE.test(version)
    )
    console.log(`Chrome ${version}`)
    watchdog = setTimeout(async () => {
      console.error(FAILURE_LINES.deadline)
      try {
        await withTimeout(browser.close(), CLOSE_MS, 'internal')
      } catch {
        // Bounded fallback: the parent process bounds and stops this process group.
      }
      process.exit(1)
    }, DEADLINE_MS)
    await runFlow(browser, base, proofFile)
    console.log(PASS_LINES.final)
  } catch (error) {
    failure = error
  } finally {
    if (watchdog) clearTimeout(watchdog)
    if (browser) {
      try {
        await withTimeout(browser.close(), CLOSE_MS, 'internal')
      } catch (error) {
        if (!failure) failure = error
      }
    }
  }
  if (failure) {
    printFailure(failure)
    process.exitCode = 1
  }
}

main().catch((error) => {
  printFailure(error)
  process.exitCode = 1
})

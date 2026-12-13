import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const script = fileURLToPath(new URL('./check-manifest.mjs', import.meta.url))
const profiles = [
    { name: 'web', entry: 'index.html', prefix: 'web-', otherPrefix: 'admin-' },
    { name: 'admin', entry: 'index.html', prefix: 'admin-', otherPrefix: 'web-' },
]

function expectedScript(file) {
    return `<script type="module" crossorigin src="/${file}"></script>`
}

function generatedHtml(file) {
    return `<!doctype html>
<html lang="en">
    <head>
        <meta charset="UTF-8" />
        <title>Fixture</title>
    </head>
    <body>
        <div id="root"></div>
        ${expectedScript(file)}
    </body>
</html>
`
}

for (const profile of profiles) {
    const expectedFile = `assets/${profile.prefix}app.js`
    const otherFile = `assets/${profile.otherPrefix}app.js`
    const cases = [
        { name: 'genuine build', content: 'ok', ok: `manifest ok: ${profile.entry} (2 bytes)` },
        { name: 'missing asset', file: `assets/${profile.prefix}missing.js`, error: 'asset missing' },
        { name: 'missing manifest', noManifest: true, error: 'manifest missing' },
        { name: 'missing entry', raw: '{}', error: 'unexpected manifest entries' },
        { name: 'wrong entry', raw: JSON.stringify({ 'src/main.tsx': { isEntry: true, file: expectedFile } }), error: 'unexpected manifest entries' },
        { name: 'extra manifest entry', content: 'ok', raw: JSON.stringify({ [profile.entry]: { isEntry: true, file: expectedFile }, 'src/main.tsx': { isEntry: true, file: expectedFile } }), error: 'unexpected manifest entries' },
        { name: 'not an entry', isEntry: false, error: 'expected entry invalid' },
        { name: 'entry from another application', file: otherFile, error: 'entry belongs to another application' },
        { name: 'redirected build', redirect: 'dist', error: 'build directory path invalid' },
        { name: 'redirected manifest', redirect: 'dist/.vite/manifest.json', error: 'manifest path invalid' },
        { name: 'zero-byte asset', file: `assets/${profile.prefix}zero.js`, content: '', error: 'asset empty' },
        { name: 'directory named like a JS asset', file: `assets/${profile.prefix}folder.js`, directory: true, error: 'asset is not a regular file' },
        { name: 'non-JavaScript entry', file: '.vite/manifest.json', error: 'expected entry invalid' },
        { name: 'parent traversal', file: 'assets/../outside.js', error: 'expected entry invalid' },
        { name: 'in-tree symlink to the same prefix', link: `${profile.prefix}real.js`, target: `assets/${profile.prefix}real.js`, targetContent: 'ok', error: 'asset is a symbolic link' },
        { name: 'cross-prefix in-tree symlink', link: `${profile.otherPrefix}app.js`, target: otherFile, targetContent: 'ok', error: 'asset is a symbolic link' },
        { name: 'symlink to HTML', link: '../index.html', error: 'asset is a symbolic link' },
        { name: 'symlinked asset directory', content: 'ok', symlinkAssets: true, error: 'asset directory is a symbolic link' },
        { name: 'missing index HTML', content: 'ok', noHtml: true, error: 'index HTML missing' },
        { name: 'redirected index HTML', content: 'ok', htmlLink: 'redirected.html', error: 'index HTML is a symbolic link' },
        { name: 'mismatched index script', content: 'ok', htmlFile: otherFile, error: 'index HTML entry mismatch' },
        { name: 'non-module index script', content: 'ok', module: false, error: 'index HTML entry mismatch' },
        { name: 'commented expected script', content: 'ok', html: generatedHtml(expectedFile).replace(expectedScript(expectedFile), `<!-- ${expectedScript(expectedFile)} -->`), error: 'index HTML comments not allowed' },
        { name: 'extra single-quoted script', content: 'ok', html: generatedHtml(expectedFile).replace('</body>', `<script src='/assets/${profile.otherPrefix}foreign.js'></script></body>`), error: 'index HTML script count invalid' },
        { name: 'extra uppercase script', content: 'ok', html: generatedHtml(expectedFile).replace('</body>', `<SCRIPT SRC="/assets/${profile.otherPrefix}foreign.js"></SCRIPT></body>`), error: 'index HTML script count invalid' },
        { name: 'extra inline script', content: 'ok', html: generatedHtml(expectedFile).replace('</body>', `<script>import "/assets/${profile.otherPrefix}foreign.js"</script></body>`), error: 'index HTML script count invalid' },
        { name: 'manifest as asset', link: '../.vite/manifest.json', error: 'asset is a symbolic link' },
        { name: 'escaping symlink to nonempty file', link: '../../outside.js', outside: 'outside', error: 'asset is a symbolic link' },
        { name: 'invalid JSON manifest', raw: '{', error: 'manifest invalid' },
    ]

    for (const c of cases) {
        test(`${profile.name}: ${c.name}`, (t) => {
            const root = mkdtempSync(join(tmpdir(), 'lumio-check-manifest-'))
            t.after(() => rmSync(root, { recursive: true, force: true }))
            const build = join(root, 'dist')
            const assetDirectory = join(build, 'assets')
            const targetAssets = c.symlinkAssets ? join(root, 'linked-assets') : assetDirectory
            const file = c.file ?? expectedFile
            const htmlFile = c.htmlFile ?? file
            mkdirSync(join(build, '.vite'), { recursive: true })

            if (c.symlinkAssets) {
                mkdirSync(targetAssets, { recursive: true })
                symlinkSync(targetAssets, assetDirectory, 'dir')
            } else {
                mkdirSync(assetDirectory, { recursive: true })
            }

            if (c.outside) writeFileSync(join(root, 'outside.js'), c.outside)
            if (!c.noManifest) {
                const manifest = c.raw ?? JSON.stringify({ [profile.entry]: { isEntry: c.isEntry ?? true, file } })
                writeFileSync(join(build, '.vite', 'manifest.json'), manifest)
            }
            if (c.target) writeFileSync(join(build, c.target), c.targetContent ?? '')
            if (c.directory) mkdirSync(join(targetAssets, basename(file)))
            else if (c.link) symlinkSync(c.link, join(build, file), 'file')
            else if (c.content !== undefined) writeFileSync(join(targetAssets, basename(file)), c.content)
            if (!c.noHtml) {
                const html = c.html ?? (c.module === false
                    ? generatedHtml(htmlFile).replace('type="module" crossorigin ', '')
                    : generatedHtml(htmlFile))

                if (c.htmlLink) {
                    writeFileSync(join(build, c.htmlLink), html)
                    symlinkSync(c.htmlLink, join(build, 'index.html'), 'file')
                } else {
                    writeFileSync(join(build, 'index.html'), html)
                }
            }
            if (c.redirect) {
                const original = join(root, c.redirect)
                const target = join(root, `redirected-${profile.name}`)
                renameSync(original, target)
                symlinkSync(target, original, original === build ? 'dir' : 'file')
            }

            const result = spawnSync(
                process.execPath,
                [script, '--root', '.', '--entry', profile.entry, '--asset-prefix', profile.prefix],
                { cwd: root, encoding: 'utf8' },
            )

            if (c.ok) {
                assert.equal(result.status, 0, result.stderr)
                assert.equal(result.stdout.trim(), c.ok)
                assert.equal(result.stderr, '')
            } else {
                assert.equal(result.status, 1)
                assert.equal(result.stdout, '')
                assert.ok(result.stderr.includes(`manifest check failed: ${c.error}`), result.stderr)
            }
        })
    }
}

import { lstatSync, readFileSync, realpathSync } from 'node:fs'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'

const assetPattern = /^assets\/[A-Za-z0-9][A-Za-z0-9._-]*\.js$/
const prefixPattern = /^[a-z][a-z0-9-]*$/

function fail(message) {
    console.error(`manifest check failed: ${message}`)
    process.exit(1)
}

function option(name, fallback) {
    const index = process.argv.indexOf(name)

    if (index === -1) return fallback

    const value = process.argv[index + 1]

    if (value === undefined || value.startsWith('--')) {
        fail(`${name} requires a value`)
    }

    return value
}

function realPath(path, message) {
    try {
        return realpathSync(path)
    } catch {
        fail(message)
    }
}

function entryStat(path, message) {
    try {
        return lstatSync(path)
    } catch {
        fail(message)
    }
}

function inside(parent, child) {
    const path = relative(parent, child)

    return path !== '..' && !path.startsWith(`..${sep}`) && !isAbsolute(path)
}

const root = resolve(option('--root', '.'))
const expectedEntry = option('--entry', 'index.html')
const assetPrefix = option('--asset-prefix', null)
const buildDirectory = resolve(root, 'dist')
const manifestPath = resolve(buildDirectory, '.vite/manifest.json')

if (assetPrefix !== null && !prefixPattern.test(assetPrefix)) {
    fail('asset prefix invalid')
}

const realRoot = realPath(root, 'application root unreadable')
const realBuild = realPath(buildDirectory, 'build directory unreadable')

if (realBuild !== resolve(realRoot, 'dist')) {
    fail('build directory path invalid')
}

const realManifest = realPath(manifestPath, 'manifest missing')

if (realManifest !== resolve(realBuild, '.vite/manifest.json')) {
    fail('manifest path invalid')
}

if (!entryStat(realManifest, 'manifest unreadable').isFile()) {
    fail('manifest is not a regular file')
}

let manifest

try {
    manifest = JSON.parse(readFileSync(realManifest, 'utf8'))
} catch {
    fail('manifest invalid')
}

if (typeof manifest !== 'object' || manifest === null || Array.isArray(manifest)) {
    fail('manifest invalid')
}

const manifestKeys = Object.keys(manifest)

if (manifestKeys.length !== 1 || manifestKeys[0] !== expectedEntry) {
    fail('unexpected manifest entries')
}

const entry = manifest[expectedEntry]

if (
    typeof entry !== 'object' ||
    entry === null ||
    Array.isArray(entry) ||
    entry.isEntry !== true ||
    typeof entry.file !== 'string' ||
    !assetPattern.test(entry.file)
) {
    fail('expected entry invalid')
}

if (assetPrefix !== null && !entry.file.startsWith(`assets/${assetPrefix}`)) {
    fail('entry belongs to another application')
}

const indexHtmlPath = resolve(realBuild, 'index.html')
const indexStat = entryStat(indexHtmlPath, 'index HTML missing')

if (indexStat.isSymbolicLink()) {
    fail('index HTML is a symbolic link')
}

if (!indexStat.isFile()) {
    fail('index HTML is not a regular file')
}

if (indexStat.size === 0) {
    fail('index HTML empty')
}

let indexHtml

try {
    indexHtml = readFileSync(indexHtmlPath, 'utf8')
} catch {
    fail('index HTML unreadable')
}

if (indexHtml.includes('<!--')) {
    fail('index HTML comments not allowed')
}

const scriptCount = indexHtml.match(/<script\b/gi)?.length ?? 0

if (scriptCount !== 1) {
    fail('index HTML script count invalid')
}

if (!indexHtml.includes(`<script type="module" crossorigin src="/${entry.file}"></script>`)) {
    fail('index HTML entry mismatch')
}

const assetPath = resolve(realBuild, entry.file)

if (!inside(realBuild, assetPath)) {
    fail('asset outside build tree')
}

const assetDirectory = dirname(assetPath)
const assetDirectoryStat = entryStat(assetDirectory, 'asset directory missing')

if (assetDirectoryStat.isSymbolicLink()) {
    fail('asset directory is a symbolic link')
}

if (!assetDirectoryStat.isDirectory()) {
    fail('asset directory is not a directory')
}

const assetStat = entryStat(assetPath, 'asset missing')

if (assetStat.isSymbolicLink()) {
    fail('asset is a symbolic link')
}

if (!assetStat.isFile()) {
    fail('asset is not a regular file')
}

if (assetStat.size === 0) {
    fail('asset empty')
}

console.log(`manifest ok: ${expectedEntry} (${assetStat.size} bytes)`)

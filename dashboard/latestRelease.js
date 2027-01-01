import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const MODULE = 'virtual:latest-release'
const RESOLVED = `\0${MODULE}`
const WEBSITE = fileURLToPath(new URL('../website', import.meta.url))
const MAX_IMAGE_WIDTH = 1200

// A recording and its poster share an immutable key. Bump the suffix to replace either.
const RECORDINGS = {
  'v16.0.0-rc.6': 'gift-cards-v1',
  'v16.0.0-rc.5': 'low-stock-v1',
  'v16.0.0-rc.4': 'storefront-analytics-v1',
}

export function tourMedia(version, origin) {
  const key = Object.hasOwn(RECORDINGS, version) && RECORDINGS[version]
  if (!origin || !key) return null
  const url = new URL(origin)
  if (url.protocol !== 'https:' || url.origin !== origin.replace(/\/$/, '')) {
    throw new Error('COMMERA_MEDIA_ORIGIN must be a public HTTPS origin without a path')
  }
  const base = `${url.origin}/commera/whatsnew/${key}`
  return { video: `${base}.mp4`, poster: `${base}.webp` }
}

function readField(source, name) {
  const value = source.match(new RegExp(`^\\s*${name}:[ \\t]*(.+)$`, 'm'))?.[1].trim() ?? ''
  if (value.startsWith('"')) return JSON.parse(value)
  return value.startsWith("'") ? value.slice(1, -1).replaceAll("''", "'") : value
}

function readMedia(frontmatter) {
  const media = frontmatter.split(/^[ \t]*- (?=type:)/m).slice(1)
  const image = media.find((item) => readField(item, 'type') === 'image')
  const video = media.find((item) => readField(item, 'type') === 'video' && readField(item, 'src').startsWith('https://'))
  const poster = video && readField(video, 'poster')
  // Only hosted clips are eligible. A local video must never enter the dashboard build.
  return {
    video: video ? readField(video, 'src') : null,
    poster: poster?.startsWith('https://') ? poster : null,
    image: image ? readImage(image) : null,
  }
}

function readImage(image) {
  const candidates = readField(image, 'srcset')
    .split(',')
    .map((candidate) => candidate.trim().split(/\s+/))
    .map(([src, width]) => ({ src, width: parseInt(width) }))
    .filter(({ width }) => width <= MAX_IMAGE_WIDTH)
    .sort((a, b) => b.width - a.width)
  return {
    src: candidates[0]?.src ?? readField(image, 'src'),
    isPortrait: Number(readField(image, 'height')) > Number(readField(image, 'width')),
  }
}

export function parseRelease(markdown) {
  const frontmatter = markdown.split(/^---[ \t]*\r?$/m)[1] ?? ''
  return {
    version: readField(frontmatter, 'version'),
    date: readField(frontmatter, 'date'),
    title: readField(frontmatter, 'title'),
    summary: readField(frontmatter, 'summary'),
    ...readMedia(frontmatter),
  }
}

export function recentReleases(releases) {
  return [...releases]
    .sort((a, b) => b.date.localeCompare(a.date) || b.version.localeCompare(a.version, 'en', { numeric: true }))
    .slice(0, 3)
}

export function latestReleaseCode(website = WEBSITE, mediaOrigin = process.env.COMMERA_MEDIA_ORIGIN) {
  const folder = join(website, 'src/content/releases')
  const files = existsSync(folder) ? readdirSync(folder).filter((file) => file.endsWith('.md')) : []
  const recent = recentReleases(files.map((file) => parseRelease(readFileSync(join(folder, file), 'utf8'))))
  const imports = []
  const entries = recent.map(({ image, ...release }, index) => {
    const recording = tourMedia(release.version, mediaOrigin)
    if (recording) return JSON.stringify({ ...release, ...recording, image: null })
    const path = image && join(website, 'public', image.src)
    if (!path || !existsSync(path)) return JSON.stringify({ ...release, image: null })
    imports.push(`import src${index} from ${JSON.stringify(path)}`)
    return `{ ...${JSON.stringify(release)}, image: { src: src${index}, isPortrait: ${image.isPortrait} } }`
  })
  return [
    ...imports,
    `export const releases = [${entries.join(', ')}]`,
    'export default releases[0] ?? null',
  ].join('\n')
}

export function latestRelease() {
  return {
    name: 'commera-latest-release',
    config: () => ({ server: { fs: { allow: [join(WEBSITE, 'public')] } } }),
    resolveId: (id) => (id === MODULE ? RESOLVED : null),
    load: (id) => (id === RESOLVED ? latestReleaseCode() : null),
  }
}

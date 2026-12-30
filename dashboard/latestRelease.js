import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const MODULE = 'virtual:latest-release'
const RESOLVED = `\0${MODULE}`
const WEBSITE = fileURLToPath(new URL('../website', import.meta.url))
const MAX_IMAGE_WIDTH = 1200

function readField(source, name) {
  const value = source.match(new RegExp(`^\\s*${name}:[ \\t]*(.+)$`, 'm'))?.[1].trim() ?? ''
  if (value.startsWith('"')) return JSON.parse(value)
  return value.startsWith("'") ? value.slice(1, -1).replaceAll("''", "'") : value
}

function readImage(frontmatter) {
  const media = frontmatter.split(/^[ \t]*- (?=type:)/m).slice(1)
  const image = media.find((item) => readField(item, 'type') === 'image')
  if (!image) return null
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
    image: readImage(frontmatter),
  }
}

export function pickLatestRelease(releases) {
  return (
    [...releases].sort(
      (a, b) => b.date.localeCompare(a.date) || b.version.localeCompare(a.version, 'en', { numeric: true }),
    )[0] ?? null
  )
}

export function latestReleaseCode(website = WEBSITE) {
  const folder = join(website, 'src/content/releases')
  const files = existsSync(folder) ? readdirSync(folder).filter((file) => file.endsWith('.md')) : []
  const release = pickLatestRelease(files.map((file) => parseRelease(readFileSync(join(folder, file), 'utf8'))))
  if (!release) return 'export default null'
  const { date, title, image } = release
  const imagePath = image && join(website, 'public', image.src)
  if (!imagePath || !existsSync(imagePath)) return `export default ${JSON.stringify({ date, title, image: null })}`
  return [
    `import src from ${JSON.stringify(imagePath)}`,
    `export default { ...${JSON.stringify({ date, title })}, image: { src, isPortrait: ${image.isPortrait} } }`,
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

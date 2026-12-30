import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { latestReleaseCode, parseRelease, pickLatestRelease } from '../../latestRelease.js'

const release = ({ version = 'v1.0.0', date = '2026-12-10', title = 'Packages', media = '' } = {}) =>
  `---\nversion: ${version}\ndate: "${date}"\ntitle: ${title}\nsummary: Text\n${media}---\n\n### Also\n\n---\ntitle: Not this one\n`

const IMAGE = `media:
  - type: video
    src: /assets/releases/demo.mp4
    title: A tour
  - type: image
    src: /assets/releases/shot.webp
    srcset: /assets/releases/shot-720.webp 720w, /assets/releases/shot-1200.webp 1200w, /assets/releases/shot.webp 2000w
    width: 2000
    height: 1232
    alt: One order.
`

function websiteWith(t, files) {
  const website = mkdtempSync(join(tmpdir(), 'website-'))
  t.after(() => rmSync(website, { recursive: true }))
  for (const [path, content] of Object.entries(files)) {
    mkdirSync(dirname(join(website, path)), { recursive: true })
    writeFileSync(join(website, path), content)
  }
  return website
}

test('a release gives its title and the largest image up to 1200px, past any video', () => {
  assert.deepEqual(parseRelease(release({ media: IMAGE })), {
    version: 'v1.0.0',
    date: '2026-12-10',
    title: 'Packages',
    image: { src: '/assets/releases/shot-1200.webp', isPortrait: false },
  })
})

test('a quoted title keeps its colon and apostrophe', () => {
  assert.equal(parseRelease(release({ title: '"Gift cards: they\'re here"' })).title, "Gift cards: they're here")
  assert.equal(parseRelease(release({ title: "'Gift cards: they''re here'" })).title, "Gift cards: they're here")
})

test('the newest date wins, and the higher version wins on the same day', () => {
  const releases = [
    { version: 'v16.0.0-beta.9', date: '2026-12-10' },
    { version: 'v16.0.0-beta.10', date: '2026-12-10' },
    { version: 'v17.0.0', date: '2026-12-01' },
  ]
  assert.equal(pickLatestRelease(releases).version, 'v16.0.0-beta.10')
  assert.equal(pickLatestRelease([]), null)
})

test('the module falls back when the website, the image, or its file is missing', (t) => {
  assert.equal(latestReleaseCode('/no/such/website'), 'export default null')
  const file = 'src/content/releases/one.md'
  for (const media of ['', IMAGE]) {
    assert.match(latestReleaseCode(websiteWith(t, { [file]: release({ media }) })), /"image":null/)
  }
  const complete = websiteWith(t, { [file]: release({ media: IMAGE }), 'public/assets/releases/shot-1200.webp': 'x' })
  assert.match(latestReleaseCode(complete), /^import src from ".*shot-1200\.webp"/)
})

test('the changelog in this repository gives a release with a title', () => {
  assert.match(latestReleaseCode(), /"title":"[^"]+/)
})

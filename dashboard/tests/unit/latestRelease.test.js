import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { latestReleaseCode, parseRelease, recentReleases, tourMedia } from '../../latestRelease.js'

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
    summary: 'Text',
    video: null,
    poster: null,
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
  assert.equal(recentReleases(releases)[0].version, 'v16.0.0-beta.10')
  assert.deepEqual(recentReleases([]), [])
})

test('the module falls back when the website, the image, or its file is missing', (t) => {
  assert.match(latestReleaseCode('/no/such/website'), /export const releases = \[\]/)
  const file = 'src/content/releases/one.md'
  for (const media of ['', IMAGE]) {
    assert.match(latestReleaseCode(websiteWith(t, { [file]: release({ media }) })), /"image":null/)
  }
  const complete = websiteWith(t, { [file]: release({ media: IMAGE }), 'public/assets/releases/shot-1200.webp': 'x' })
  assert.match(latestReleaseCode(complete), /^import src0 from ".*shot-1200\.webp"/)
})

test('the changelog in this repository gives a release with a title', () => {
  assert.match(latestReleaseCode(), /"title":"[^"]+/)
})

test('only three recent releases are shown, and only hosted videos are included', (t) => {
  const url = 'https://media.example.com/demo.mp4'
  const media = IMAGE.replace('/assets/releases/demo.mp4', url)
  const code = latestReleaseCode(websiteWith(t, {
    'src/content/releases/old.md': release({ date: '2026-11-30', title: 'Too old' }),
    'src/content/releases/one.md': release({ version: 'v1.0.1', media: IMAGE }),
    'src/content/releases/two.md': release({ version: 'v1.0.2' }),
    'src/content/releases/three.md': release({ version: 'v1.0.3', media }),
  }))
  assert.ok(code.includes(url))
  assert.doesNotMatch(code, /Too old|assets\/releases\/demo.mp4/)
  assert.match(code, /v1.0.3.*v1.0.2.*v1.0.1/)
})

test('a tour recording and its poster use the same versioned key on the public bucket', () => {
  const origin = 'https://media.example.com'
  const base = `${origin}/commera/whatsnew/gift-cards-v1`
  assert.deepEqual(tourMedia('v16.0.0-rc.6', origin + '/'), {
    video: `${base}.mp4`,
    poster: `${base}.webp`,
  })
  assert.equal(tourMedia('v16.0.0-rc.6', ''), null)
  assert.equal(tourMedia('v17.0.0', origin), null)
  for (const invalid of ['http://example.com', origin + '/folder', origin + '?token=value', 'https://user@example.com']) {
    assert.throws(() => tourMedia('v16.0.0-rc.6', invalid), /COMMERA_MEDIA_ORIGIN/)
  }
})

test('hosted tour media skips the bundled screenshot and falls back when the bucket is unset', (t) => {
  const website = websiteWith(t, {
    'src/content/releases/one.md': release({ version: 'v16.0.0-rc.5', media: IMAGE }),
    'public/assets/releases/shot-1200.webp': 'x',
  })
  const hosted = latestReleaseCode(website, 'https://media.example.com')
  assert.match(hosted, /low-stock-v1\.mp4/)
  assert.match(hosted, /low-stock-v1\.webp/)
  assert.doesNotMatch(hosted, /import src|assets\/releases/)
  const offline = latestReleaseCode(website, '')
  assert.match(offline, /import src0/)
  assert.doesNotMatch(offline, /whatsnew\//)
})

test('a local changelog video does not hide a later hosted video or its poster', () => {
  const media = IMAGE + `  - type: video
    src: https://media.example.com/news-v2.mp4
    poster: https://media.example.com/news-v2.webp
`
  const entry = parseRelease(release({ media }))
  assert.equal(entry.video, 'https://media.example.com/news-v2.mp4')
  assert.equal(entry.poster, 'https://media.example.com/news-v2.webp')
})

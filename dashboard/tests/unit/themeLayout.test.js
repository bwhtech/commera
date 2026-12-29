import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadWithBoot } from '../helpers/loadWithBoot.js'

const calls = []
let answer = () => ({ data: null, error: null })
globalThis.themeLayoutTest = { attempt: (...args) => (calls.push(args), answer(...args)) }

const { acceptsSection, blockLabel, createLayoutEditor, inPageOrder, isLastRequired } = await loadWithBoot(
  'data/themeLayout.js',
  { storefrontLanguages: [{ code: 'en' }] },
  {
    core: 'export const refDebounced = (value) => value',
    adminCaller: `export const createAdminCaller = () => ({
      loading: { value: false },
      attempt: async (...args) => globalThis.themeLayoutTest.attempt(...args),
      call: async (...args) => (await globalThis.themeLayoutTest.attempt(...args)).data,
    })`,
    api: 'export const useAdminAction = () => ({}); export const useAdminRead = () => ({})',
    errors: 'export const isStaleWrite = () => false',
    previewEntry: 'export const rememberPreviewEntry = () => {}; export const rememberedPreviewEntry = () => null',
    capturePage: 'export const capturePage = () => {}',
    sequence: 'let last = 0; export const createSequence = () => ({ next: () => ++last, isLatest: (ticket) => ticket === last })',
    sectionSettingToField: 'export const readableName = (name) => name',
  },
)

test('a page offers only the sections the server accepts on it', () => {
  assert.equal(acceptsSection({}, 'index'), true)
  assert.equal(acceptsSection({ pages: ['product'] }, 'index'), false)
  assert.equal(acceptsSection({ pages: ['product'] }, 'product'), true)
  assert.equal(acceptsSection({ pages: ['product'] }, 'footer_group'), false)
  assert.equal(acceptsSection({ groups: ['footer_group'] }, 'footer_group'), true)
  assert.equal(acceptsSection({ groups: ['footer_group'] }, 'index'), false)
})

test('only the last shown copy of a required section is locked', () => {
  const list = { id: 'a', type: 'list' }
  const copy = { id: 'b', type: 'list' }
  assert.equal(isLastRequired([list], list, { required: true }), true)
  assert.equal(isLastRequired([list], list, {}), false)
  assert.equal(isLastRequired([list, copy], list, { required: true }), false)
  assert.equal(isLastRequired([list, { ...copy, hidden: true }], list, { required: true }), true)
  assert.equal(isLastRequired([{ ...list, hidden: true }], { ...list, hidden: true }, { required: true }), false)
})

test('pages are listed in shopping order, unknown ones last', () => {
  assert.deepEqual(inPageOrder(['custom', 'page', 'index', 'search', 'product']), ['index', 'product', 'search', 'page', 'custom'])
})

test('blocks of one type are numbered by position, a single one is not', () => {
  const schema = { blocks: { slide: { name: 'Slide' }, note: { name: 'Note' } } }
  const section = { blocks: [{ id: 'x', type: 'slide' }, { id: 'n', type: 'note' }, { id: 'y', type: 'slide' }] }
  assert.deepEqual(section.blocks.map((block) => blockLabel(section, block, schema)), ['Slide 1', 'Note', 'Slide 2'])
})

test('a section is added only to a loaded page that accepts it', async () => {
  const editor = createLayoutEditor('Test')
  const schemas = [{ type: 'hero', pages: ['index'] }, { type: 'text' }]
  answer = (method, { page }) => ({ data: { page, pages: ['index', 'product'], section_schemas: schemas, settings: {}, draft_layout: { sections: [] } }, error: null })
  await editor.load('product')
  editor.addSection('index', 'text')
  editor.addSection('product', 'hero')
  assert.deepEqual(editor.state.parts[0].layout.sections, [])
  editor.addSection('product', 'text')
  assert.equal(editor.state.parts[0].layout.sections.length, 1)
})

test('a page switch is known from the pick until the new page is here', async () => {
  const editor = createLayoutEditor('Test')
  const page = (name) => ({ data: { page: name, pages: ['index', 'product'], section_schemas: [], settings: {}, draft_layout: { sections: [] } }, error: null })
  answer = (method, { page: name }) => page(name)
  await editor.load('index')
  const switching = editor.switchPage('product')
  assert.equal(editor.isSwitchingPage.value, true)
  await switching
  assert.equal(editor.isSwitchingPage.value, false)
})

test('a page that fails to load can be retried or left for the page shown before', async () => {
  const page = (name) => ({ data: { page: name, pages: ['index', 'product'], section_schemas: [], settings: {}, draft_layout: { sections: [] } }, error: null })
  const editor = createLayoutEditor('Test')
  answer = (method, { page: name }) => page(name)
  assert.equal(await editor.load('index'), true)

  answer = () => ({ data: null, error: new Error('no layout') })
  calls.length = 0
  await editor.switchPage('product')
  assert.equal(editor.state.requestedPage, 'product')
  assert.ok(editor.state.loadError)
  assert.deepEqual(calls[0][2], { quiet: true }, 'the page shows the error, so no toast repeats it')

  answer = (method, { page: name }) => page(name)
  await editor.switchPage('index')
  assert.equal(editor.state.loadError, null)
  assert.equal(editor.state.page, 'index')
})

test('making a theme live saves first and stops when the save is refused', async () => {
  const editor = createLayoutEditor('Test')
  const page = (name) => ({ page: name, pages: ['index'], section_schemas: [{ type: 'text' }], settings: {}, live: false, live_theme: 'Other', draft_layout: { sections: [] } })
  answer = (method, { page: name }) => ({ data: page(name), error: null })
  await editor.load('index')
  editor.addSection('index', 'text')

  answer = () => ({ data: null, error: new Error('refused') })
  calls.length = 0
  assert.equal(await editor.makeLive(), false)
  assert.deepEqual(calls.map(([method]) => method), ['save_draft'])
  assert.equal(editor.state.live, false)

  answer = (method, { page: name }) => ({ data: { ...page(name), live: true, live_theme: 'Test' }, error: null })
  calls.length = 0
  assert.equal(await editor.makeLive(), true)
  assert.deepEqual(calls.map(([method]) => method), ['save_draft', 'make_live', 'get_editor'])
  assert.equal(editor.state.live, true)
})

test('publishing without the unsaved changes sends the saved draft and keeps the edits', async () => {
  const editor = createLayoutEditor('Test')
  const draft = { sections: [{ id: 'a', type: 'text', settings: {}, blocks: [] }] }
  const page = (published) => ({ page: 'index', pages: ['index'], section_schemas: [{ type: 'text' }], settings: {}, live: true, live_theme: 'Test', draft_layout: draft, published_layout: published })
  answer = () => ({ data: page({ sections: [] }), error: null })
  await editor.load('index')
  assert.equal(editor.hasDraftToPublish.value, true)
  editor.addSection('index', 'text')

  answer = () => ({ data: page(draft), error: null })
  calls.length = 0
  assert.equal(await editor.publish({ includeUnsaved: false }), true)
  assert.deepEqual(calls.map(([method]) => method), ['publish'])
  assert.deepEqual(calls[0][1].layout, draft)
  assert.equal(editor.state.parts[0].layout.sections.length, 2)
  assert.equal(editor.hasUnsavedChanges.value, true)
  assert.equal(editor.hasDraftToPublish.value, false)
})

test('making a theme live without the unsaved changes keeps the edits', async () => {
  const editor = createLayoutEditor('Test')
  const page = (live) => ({ page: 'index', pages: ['index'], section_schemas: [{ type: 'text' }], settings: {}, live, live_theme: live ? 'Test' : 'Other', draft_layout: { sections: [] } })
  answer = () => ({ data: page(false), error: null })
  await editor.load('index')
  editor.addSection('index', 'text')

  answer = () => ({ data: page(true), error: null })
  calls.length = 0
  assert.equal(await editor.makeLive({ includeUnsaved: false }), true)
  assert.deepEqual(calls.map(([method]) => method), ['make_live', 'get_editor'])
  assert.equal(editor.state.parts[0].layout.sections.length, 1)
  assert.equal(editor.hasUnsavedChanges.value, true)
})

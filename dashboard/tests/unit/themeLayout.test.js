import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import * as Vue from 'vue'
import { loadComponent, mount, findNode, shell } from '../helpers/mountVue.js'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

const calls = []
const errorToasts = []
let answer = () => ({ data: null, error: null })
let staleCheck = () => false
globalThis.themeLayoutTest = {
  attempt: (...args) => (calls.push(args), answer(...args)),
  toast: { error: (message) => errorToasts.push(message) },
  isStaleWrite: (error) => staleCheck(error),
}

async function loadThemeLayout() {
  const source = await readFile(new URL('../../src/data/themeLayout.js', import.meta.url), 'utf8')
  const imports = {
    vue: `export { computed, effectScope, reactive, ref, watch } from '${import.meta.resolve('vue')}'`,
    '@vueuse/core': 'export const refDebounced = (value) => value',
    'frappe-ui': 'export const toast = globalThis.themeLayoutTest.toast',
    './adminCaller': `export const createAdminCaller = () => ({
      loading: { value: false },
      attempt: async (...args) => globalThis.themeLayoutTest.attempt(...args),
      call: async (...args) => (await globalThis.themeLayoutTest.attempt(...args)).data,
    })`,
    './boot': "export const storefrontLanguages = [{ code: 'en' }]",
    './api': 'export const useAdminAction = () => ({}); export const useAdminRead = () => ({}); export const wasAborted = (error) => error?.name === "AbortError"',
    './errors': 'export const errorMessage = (error) => error?.message ?? "Something went wrong"; export const isStaleWrite = (error) => globalThis.themeLayoutTest.isStaleWrite(error)',
    './translation': 'export const __ = (text, args = []) => text.replace(/\\{(\\d+)\\}/g, (_, index) => args[index])',
    '../ia/previewEntry': 'export const rememberPreviewEntry = () => {}; export const rememberedPreviewEntry = () => null',
    '../utils/capturePage': 'export const capturePage = () => {}',
    '../utils/sequence': 'let last = 0; export const createSequence = () => ({ next: () => ++last, isLatest: (ticket) => ticket === last })',
    '../utils/sectionSettingToField': 'export const readableName = (name) => name',
  }
  let transformed = source
  for (const [path, stub] of Object.entries(imports)) {
    transformed = transformed.replace(`'${path}'`, `'${moduleUrl(stub)}'`)
  }
  return import(moduleUrl(transformed))
}

const { acceptsSection, blockLabel, createLayoutEditor, inPageOrder, isLastRequired } = await loadThemeLayout()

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
  const page = (name) => ({ page: name, pages: ['index'], section_schemas: [{ type: 'text' }], settings: {}, live: false, draft_layout: { sections: [] } })
  answer = (method, { page: name }) => ({ data: page(name), error: null })
  await editor.load('index')
  editor.addSection('index', 'text')

  answer = () => ({ data: null, error: new Error('refused') })
  calls.length = 0
  assert.equal(await editor.makeLive(), false)
  assert.deepEqual(calls.map(([method]) => method), ['save_draft'])
  assert.equal(editor.state.live, false)

  answer = (method, { page: name }) => ({ data: { ...page(name), live: true }, error: null })
  calls.length = 0
  assert.equal(await editor.makeLive(), true)
  assert.deepEqual(calls.map(([method]) => method), ['save_draft', 'make_live', 'get_editor'])
  assert.equal(editor.state.live, true)
})

test('publishing without the unsaved changes sends the saved draft and keeps the edits', async () => {
  const editor = createLayoutEditor('Test')
  const draft = { sections: [{ id: 'a', type: 'text', settings: {}, blocks: [] }] }
  const page = (published) => ({ page: 'index', pages: ['index'], section_schemas: [{ type: 'text' }], settings: {}, live: true, draft_layout: draft, published_layout: published })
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
  const page = (live) => ({ page: 'index', pages: ['index'], section_schemas: [{ type: 'text' }], settings: {}, live, draft_layout: { sections: [] } })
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

test('publishScope and discardScope track current page and shared sections separately', async () => {
  const editor = createLayoutEditor('Test')
  const schemas = [
    { type: 'text' },
    { type: 'announcement', groups: ['header_group'] },
  ]
  const partData = (page) => ({
    data: {
      page,
      pages: ['header_group', 'index', 'footer_group'],
      section_schemas: schemas,
      settings: {},
      draft_layout: { sections: [] },
      published_layout: { sections: [] },
    },
    error: null,
  })
  answer = (_method, { page }) => partData(page)
  await editor.load('index')
  assert.deepEqual(editor.publishScope.value, { page: false, shared: false })

  editor.addSection('index', 'text')
  assert.deepEqual(editor.publishScope.value, { page: true, shared: false })
  assert.deepEqual(editor.discardScope.value, { page: true, shared: false })

  editor.addSection('header_group', 'announcement')
  assert.deepEqual(editor.publishScope.value, { page: true, shared: true })
  assert.deepEqual(editor.discardScope.value, { page: true, shared: true })

  editor.removeSection('index', 'text-1')
  assert.deepEqual(editor.publishScope.value, { page: false, shared: true })
  assert.deepEqual(editor.discardScope.value, { page: false, shared: true })
})

test('a stale layout write reloads quietly and toasts the reload explanation once', async () => {
  const editor = createLayoutEditor('Test')
  const schemas = [{ type: 'text' }]
  const freshData = (heading = 'Latest') => ({
    data: {
      page: 'index',
      pages: ['index'],
      section_schemas: schemas,
      settings: {},
      draft_layout: { sections: [{ id: 'text-1', type: 'text', settings: { heading } }] },
      published_layout: { sections: [] },
      revision: 'rev-2',
    },
    error: null,
  })
  answer = () => freshData('Initial')
  await editor.load('index')
  editor.addSection('index', 'text')

  calls.length = 0
  errorToasts.length = 0
  staleCheck = (error) => error?.type === 'TimestampMismatchError'
  answer = (method) => {
    if (method === 'save_draft') {
      return { data: null, error: Object.assign(new Error('stale'), { type: 'TimestampMismatchError' }) }
    }
    return freshData('From elsewhere')
  }

  assert.equal(await editor.save(), false)
  assert.deepEqual(calls[0][2], { quiet: true })
  assert.deepEqual(errorToasts, [
    'This page changed elsewhere, so the latest version was loaded. Your unsaved edits could not be saved.',
  ])
  assert.equal(editor.state.parts[0].layout.sections[0].settings.heading, 'From elsewhere')

  errorToasts.length = 0
  staleCheck = () => false
  editor.addSection('index', 'text')
  answer = () => ({ data: null, error: new Error('Invalid layout') })
  assert.equal(await editor.save(), false)
  assert.deepEqual(errorToasts, ['Invalid layout'])
})

test('ThemeSettingsPanel explains live store save scope and inactive theme switching', async () => {
  const isStorefrontPublished = Vue.ref(true)
  const component = loadComponent('components/storefront/ThemeSettingsPanel', {
    Button: { props: ['label', 'disabled'], render() { return Vue.h('button', { disabled: this.disabled }, this.label) } },
    FormLabel: shell,
    ScrollArea: { render() { return Vue.h('div', this.$slots.default?.()) } },
    SettingsFieldControl: shell,
    isStorefrontPublished,
    normalize: (value) => value ?? '',
  })

  const state = Vue.reactive({ theme: 'Autumn', live: false, settings: { groups: [] } })
  const fixture = mount({ render: () => Vue.h(component, { editor: { state, saveThemeSettings: async () => true } }) })
  try {
    assert.ok(findNode(fixture.root, (node) => node.text === 'Switch to {0} to edit its theme settings.'))
    assert.ok(findNode(fixture.root, (node) => node.type === 'button' && node.text === 'Save theme settings'))
    assert.equal(findNode(fixture.root, (node) => node.text === 'Applies to your live store immediately. Layout drafts are not published.'), undefined)

    state.live = true
    await Vue.nextTick()
    assert.ok(findNode(fixture.root, (node) => node.text === 'Applies to your live store immediately. Layout drafts are not published.'))

    isStorefrontPublished.value = false
    await Vue.nextTick()
    assert.equal(findNode(fixture.root, (node) => node.text === 'Applies to your live store immediately. Layout drafts are not published.'), undefined)
  } finally {
    fixture.unmount()
  }
})

function mountWithStyle(component) {
  const node = (type, text = '') => ({ type, text, children: [], props: {}, style: {} })
  const renderer = Vue.createRenderer({
    createElement: node,
    createText: (text) => node('text', text),
    createComment: () => node('comment'),
    setText: (element, text) => { element.text = text },
    setElementText: (element, text) => { element.text = text },
    patchProp: (element, key, _previous, value) => { element.props[key] = value },
    parentNode: (element) => element.parent,
    nextSibling: (element) => element.parent?.children[element.parent.children.indexOf(element) + 1] ?? null,
    insert(element, parent, anchor) {
      element.parent = parent
      const index = anchor ? parent.children.indexOf(anchor) : -1
      if (index < 0) parent.children.push(element)
      else parent.children.splice(index, 0, element)
    },
    remove(element) { element.parent.children.splice(element.parent.children.indexOf(element), 1) },
  })
  const root = node('root')
  const app = renderer.createApp(component)
  app.config.globalProperties.__ = (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index])
  app.mount(root)
  return { root, unmount: () => app.unmount() }
}

test('ThemeLayoutEditor scopes publish and discard dialogs to changed page and shared sections', async () => {
  const dialogs = []
  const isStorefrontPublished = Vue.ref(true)
  const publishScope = Vue.ref({ page: true, shared: false })
  const discardScope = Vue.ref({ page: true, shared: false })
  const state = Vue.reactive({
    theme: 'Autumn',
    page: 'index',
    requestedPage: 'index',
    pages: ['index'],
    hasPreviewEntries: false,
    loaded: true,
    loadError: null,
    live: true,
    selection: null,
    schemas: [],
  })
  const component = loadComponent('pages/storefront/ThemeLayoutEditor', {
    useRoute: () => ({ params: { theme: 'Autumn' }, query: {} }),
    createReusableTemplate: () => [
      { render() { return null } },
      { render() { return null } },
    ],
    useLocalStorage: (_key, fallback) => Vue.ref(fallback),
    usePageQuery: () => Vue.ref(false),
    SplitterGroup: shell, SplitterPanel: shell, SplitterResizeHandle: shell,
    Badge: shell, Breadcrumbs: shell, Dropdown: shell, Skeleton: shell, TabButtons: shell,
    EmptyState: shell, LayoutPreviewCanvas: shell, LayoutPreviewFrame: shell,
    LayoutSectionPicker: shell, LayoutSectionTree: shell, LayoutSettingsPanel: shell,
    PreviewEntryPicker: shell, ThemeSettingsPanel: shell, PreviewOptions: shell,
    Button: { props: ['label'], emits: ['click'], render() { return Vue.h('button', { onClick: () => this.$emit('click') }, this.label) } },
    dialog: { confirm: (options) => dialogs.push(options) },
    toast: { info() {}, success() {} },
    SECTION_GROUPS: ['header_group', 'footer_group'],
    inPageOrder: (pages) => pages,
    pageLabel: (page) => ({ index: 'Home page' })[page] ?? page,
    saveThemeThumbnail: async () => {},
    createLayoutEditor: () => ({
      state,
      hasUnsavedChanges: Vue.ref(false),
      hasUnpublishedChanges: Vue.ref(true),
      hasDraftToPublish: Vue.ref(true),
      publishScope,
      discardScope,
      isSwitchingPage: Vue.ref(false),
      busy: Vue.ref(false),
      saveIfChanged: async () => true,
      switchPage: async () => {},
      load: async () => true,
      select() {},
      publish: async () => true,
      makeLive: async () => true,
      discard: async () => true,
    }),
    errorMessage: String,
    isStorefrontPublished,
    rememberPreviewEntry() {},
    confirmLeave: async () => true,
    useUnsavedGuard() {},
    __: (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index]),
  })
  const fixture = mountWithStyle(component)
  try {
    await Vue.nextTick()
    const click = (label) =>
      findNode(fixture.root, (node) => node.type === 'button' && node.text === label).props.onClick()

    click('Publish')
    assert.equal(dialogs.at(-1).title, 'Publish Home page?')
    assert.equal(dialogs.at(-1).confirmLabel, 'Publish page')
    assert.equal(dialogs.at(-1).message, 'Shoppers see this updated layout straight away. Drafts on other pages stay unpublished.')

    publishScope.value = { page: true, shared: true }
    click('Publish')
    assert.equal(dialogs.at(-1).title, 'Publish Home page and shared sections?')
    assert.equal(dialogs.at(-1).confirmLabel, 'Publish layout')
    assert.equal(
      dialogs.at(-1).message,
      'Shoppers see this updated layout straight away. Drafts on other pages stay unpublished. Header and footer changes apply across every page.',
    )

    publishScope.value = { page: false, shared: true }
    isStorefrontPublished.value = false
    click('Publish')
    assert.equal(dialogs.at(-1).title, 'Publish shared header and footer?')
    assert.equal(dialogs.at(-1).confirmLabel, 'Publish layout')
    assert.equal(
      dialogs.at(-1).message,
      'This updates the layout. Your store stays private, and drafts on other pages stay unpublished.',
    )

    state.live = false
    click('Publish')
    assert.equal(dialogs.at(-1).title, 'Publish Autumn?')
    assert.equal(dialogs.at(-1).confirmLabel, 'Publish theme')
    assert.equal(
      dialogs.at(-1).message,
      'Autumn becomes your current theme while your store stays private.',
    )

    discardScope.value = { page: true, shared: false }
    click('Discard')
    assert.equal(dialogs.at(-1).title, 'Discard changes to Home page?')
    assert.equal(dialogs.at(-1).confirmLabel, 'Discard changes')
    assert.equal(
      dialogs.at(-1).message,
      "Reverts this layout to this theme's last published version. Drafts on other pages are kept.",
    )

    state.live = true
    isStorefrontPublished.value = true
    discardScope.value = { page: false, shared: true }
    click('Discard')
    assert.equal(dialogs.at(-1).title, 'Discard shared header and footer changes?')
    assert.equal(
      dialogs.at(-1).message,
      'Reverts this layout to what is live on your store. Drafts on other pages are kept.',
    )
  } finally {
    fixture.unmount()
  }
})

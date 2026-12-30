import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { compileScript, parse } from '@vue/compiler-sfc'
import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'

const source = await readFile(new URL('../../src/pages/storefront/Themes.vue', import.meta.url), 'utf8')
const { descriptor } = parse(source)
const compiled = compileScript(descriptor, { id: 'theme-library-test', inlineTemplate: true })
const moduleUrl = (code) => `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`
const vueUrl = import.meta.resolve('vue')
const stubUrl = moduleUrl(
  `export default { props: ['theme', 'title'], template: '<div :data-theme="theme && theme.name">{{ title }}<slot /></div>' }`,
)
let code = compiled.content.replaceAll('from "vue"', `from '${vueUrl}'`).replaceAll("from 'vue'", `from '${vueUrl}'`)
code = code.replace(/import .* from '([^']+)'/g, (line, path) => {
  if (path.endsWith('.vue')) return line.replace(path, stubUrl)
  if (path === 'frappe-ui') return `import Stub from '${stubUrl}'; const Button = Stub, Skeleton = Stub`
  if (path === '@vueuse/core') return 'const useLocalStorage = (key, initial) => ({ value: initial })'
  if (path.endsWith('/theme')) return 'const useTheme = () => globalThis.themeLibraryTest'
  if (path.endsWith('/storePreview')) return 'const captureMissingThumbnails = () => {}'
  if (path.endsWith('/errors')) return 'const errorMessage = String'
  if (path.endsWith('/translation')) return 'const __ = (message) => message'
  if (path.endsWith('/useCreateQuery')) return 'const useCreateQuery = () => {}'
  return line
})

test('the theme library leaves out the base theme and the old default theme', async () => {
  globalThis.themeLibraryTest = {
    themes: ref([
      { name: 'Commera Standard', live: true },
      { name: 'Christmas', live: false },
      { name: 'Shop Default Theme', live: false },
      { name: 'Shop Base Theme', live: false, is_base: true },
    ]),
    storeThemes: ref([{ name: 'new-year', theme_name: 'New Year' }]),
    storeError: ref(null),
    storeLoading: ref(false),
    installingName: ref(null),
    installedName: ref(null),
    loadError: ref(null),
    loading: ref(false),
    builderInstalled: ref(false),
    load: async () => {},
    loadStore: async () => {},
    activatingName: ref(null),
  }
  const { default: Themes } = await import(moduleUrl(code))
  const html = await renderToString(createSSRApp(Themes))

  assert.match(html, /data-theme="Christmas"/)
  assert.doesNotMatch(html, /data-theme="Shop Default Theme"/)
  assert.doesNotMatch(html, /data-theme="Shop Base Theme"/)
  assert.match(html, /data-store-themes[^]*data-theme="new-year"/)
})

test('theme switch and delete dialogs reflect storefront privacy, Builder fallback, and theme source', async () => {
  const dialogs = []
  const toasts = []
  const isStorefrontPublished = ref(true)
  globalThis.themeStoreTest = {
    isStorefrontPublished,
    dialog: {
      confirm: (options) => dialogs.push({ kind: 'confirm', ...options }),
      danger: (options) => dialogs.push({ kind: 'danger', ...options }),
    },
    toast: {
      dismiss() {},
      success: (message) => toasts.push(message),
    },
    caller: {
      loading: ref(false),
      attempt: async () => ({
        data: { themes: [{ name: 'Commera Standard', theme_name: 'Commera Standard', live: true }] },
        error: null,
      }),
      call: async () => ({ themes: [] }),
    },
  }
  const themeSource = await readFile(new URL('../../src/data/theme.js', import.meta.url), 'utf8')
  const imports = {
    vue: `export { computed, ref } from '${vueUrl}'`,
    'frappe-ui': 'export const dialog = globalThis.themeStoreTest.dialog; export const toast = globalThis.themeStoreTest.toast',
    './adminCaller': 'export const createAdminCaller = () => globalThis.themeStoreTest.caller',
    './storefront': 'export const isStorefrontPublished = globalThis.themeStoreTest.isStorefrontPublished',
    './translation': 'export const __ = (text, args = []) => text.replace(/\\{(\\d+)\\}/g, (_, index) => args[index])',
  }
  let transformed = themeSource
  for (const [path, stub] of Object.entries(imports)) {
    transformed = transformed.replace(`'${path}'`, `'${moduleUrl(stub)}'`)
  }
  const { useTheme } = await import(moduleUrl(transformed))
  const store = useTheme()
  await store.load()

  store.confirmSwitch({ name: 'Autumn', theme_name: 'Autumn', theme_type: 'Builder' })
  assert.match(dialogs.at(-1).message, /Shoppers see Autumn straight away\. Commera Standard moves to the theme library/)
  assert.match(dialogs.at(-1).message, /Any unpublished Builder pages fall back to the starter theme\./)
  await dialogs.at(-1).onConfirm()
  assert.equal(toasts.at(-1), 'Autumn is now the live theme')

  await store.load()
  isStorefrontPublished.value = false
  store.confirmSwitch({ name: 'Winter', theme_name: 'Winter', theme_type: 'Sections' })
  assert.equal(
    dialogs.at(-1).message,
    'Winter becomes your current theme while your store stays private. Commera Standard moves to the theme library and keeps all its changes.',
  )
  await dialogs.at(-1).onConfirm()
  assert.equal(toasts.at(-1), 'Winter is now the current theme')

  store.confirmDelete({ name: 'Winter', theme_name: 'Winter', marketplace_theme: 'winter' })
  assert.equal(
    dialogs.at(-1).message,
    'Removes Winter, its layouts, and its custom files. You can reinstall a fresh copy from More themes later.',
  )

  store.confirmDelete({ name: 'Custom', theme_name: 'Custom', marketplace_theme: null })
  assert.equal(
    dialogs.at(-1).message,
    'Permanently deletes Custom, its layouts, and all its files. This cannot be undone.',
  )
})

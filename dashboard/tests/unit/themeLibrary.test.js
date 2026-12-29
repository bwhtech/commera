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

import { readFile } from 'node:fs/promises'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

let loads = 0

// ia/plugins.js reads the boot once, as it loads, so each boot needs a fresh copy of the module.
export async function loadPluginNav(plugins) {
  globalThis.plugins = plugins
  const source = await readFile(new URL('../../src/ia/plugins.js', import.meta.url), 'utf8')
  const transformed = source
    .replace("'vue'", `'${import.meta.resolve('vue')}'`)
    .replace("'../components/AppIcon.vue'", `'${moduleUrl('export default {}')}'`)
    .replace("'../data/boot'", `'${import.meta.resolve('../../src/data/boot.js')}'`)
    .replace("'../data/translation'", `'${moduleUrl('export const __ = (text) => text')}'`)
    .replace("'../plugin-api/sidebar'", `'${moduleUrl('export const runSidebarAction = () => {}')}'`)
    .replace("'./settingsRoute'", `'${moduleUrl('export const openSettings = () => {}')}'`)
  try {
    return await import(moduleUrl(`${transformed}\n// ${++loads}`))
  } finally {
    delete globalThis.plugins
  }
}

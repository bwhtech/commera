import { loadWithBoot } from './loadWithBoot.js'

export function loadPluginNav(plugins) {
  return loadWithBoot('ia/plugins.js', {}, {
    boot: `export const bootValue = () => (${JSON.stringify(plugins)})`,
    'AppIcon.vue': 'export default {}',
    sidebar: 'export const runSidebarAction = () => {}',
    settingsRoute: 'export const openSettings = () => {}',
  })
}

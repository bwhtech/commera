import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

// ia/plugins.js imports a .vue file, so it runs here with its imports stubbed and the boot's plugins given.
function loadPlugins(plugins) {
  const source = readFileSync(new URL('../../src/ia/plugins.js', import.meta.url), 'utf8')
  const names = [...source.matchAll(/^export function (\w+)/gm)].map((match) => match[1])
  const body = source
    .replace(/^import [\s\S]*? from ['"][^'"]+['"]\n/gm, '')
    .replace(/^export /gm, '')
  const stubs = { h: () => null, AppIcon: {}, bootValue: () => plugins, __: (text) => text, runSidebarAction() {}, openSettings() {} }
  return new Function(...Object.keys(stubs), `${body}\nreturn { ${names.join(', ')} }`)(...Object.values(stubs))
}

const action = (app, extra = {}) => ({ place: 'sidebar', app, name: 'settings', label: 'Shipping settings', ...extra })

test('an app whose only row is a sidebar action keeps the icon that action declares', () => {
  const { pluginNavItems } = loadPlugins({
    apps: { ship: { title: 'Ship', icon_url: '/logo.svg' } },
    entries: [action('ship', { icon: 'truck' })],
  })
  assert.equal(pluginNavItems()[0].icon, 'lucide-truck')
})

test('a single sidebar action without an icon wears its app icon', () => {
  const { pluginNavItems } = loadPlugins({ apps: { ship: { title: 'Ship' } }, entries: [action('ship')] })
  assert.equal(pluginNavItems()[0].icon, 'lucide-blocks')
})

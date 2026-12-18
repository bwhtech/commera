import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const PLUGIN_API_INDEX = new URL('../../src/plugin-api/index.js', import.meta.url)

// @commera/admin is a public, additive-only contract imported by external plugins.
const REQUIRED_EXPORTS = [
  'useMethodRead',
  'useMethodAction',
  'money',
  'shortDate',
  'EmptyState',
  'ListPagination',
  'ListSkeleton',
  'ResponsiveButton',
  'StatusBadge',
  '__',
  'useAction',
  'useCard',
  'usePlugin',
  'usePage',
  'usePolling',
]

// Dashboard chrome frames are owned by Commera; plugins reach them via usePage/useCard/useAction.
const FORBIDDEN_CHROME_EXPORTS = [
  'AppPageHeader',
  'PageBody',
  'PluginPageFrame',
  'PluginCardFrame',
  'PluginActionDialog',
  'PluginSettingsPanel',
]

test('@commera/admin keeps all public exports and never exposes internal frame wrappers', () => {
  const source = readFileSync(PLUGIN_API_INDEX, 'utf8')
  const exported = new Set()
  for (const match of source.matchAll(/export\s*\{([^}]+)\}/g)) {
    for (const part of match[1].split(',')) {
      const cleaned = part.trim()
      if (!cleaned) continue
      const alias = cleaned.split(/\s+as\s+/).pop().trim()
      exported.add(alias)
    }
  }

  for (const name of REQUIRED_EXPORTS) {
    assert.ok(exported.has(name), `Missing required @commera/admin export: ${name}`)
  }
  for (const forbidden of FORBIDDEN_CHROME_EXPORTS) {
    assert.ok(!exported.has(forbidden), `Forbidden chrome wrapper exported from @commera/admin: ${forbidden}`)
  }
})

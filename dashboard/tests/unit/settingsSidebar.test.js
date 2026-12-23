import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const dialogSource = readFileSync(
  new URL('../../src/components/settings/AppSettingsDialog.vue', import.meta.url),
  'utf8',
)
const settingsSource = readFileSync(new URL('../../src/ia/settings.js', import.meta.url), 'utf8')
const accountSource = readFileSync(new URL('../../src/data/account.js', import.meta.url), 'utf8')

function extractValues(source, pattern) {
  return [...source.matchAll(pattern)].map((match) => match[1])
}

test('SettingsSidebar is driven by SETTINGS_NAV_GROUPS and matches SettingsContent panel order', () => {
  const sidebarBlock = dialogSource.match(/<SettingsSidebar[\s\S]*?<\/SettingsSidebar>/)?.[0] ?? ''
  const panelValues = extractValues(dialogSource, /<SettingsPanel\b[^>]*\svalue="([^"]+)"/g)
  const tabValues = extractValues(settingsSource, /\bvalue:\s*'([^']+)'/g)

  assert.match(sidebarBlock, /v-for="group in SETTINGS_NAV_GROUPS"/)
  assert.equal(extractValues(sidebarBlock, /<SettingsNavItem\b[^>]*\svalue="([^"]+)"/g).length, 0)
  assert.deepEqual(tabValues, panelValues)
  assert.ok(!tabValues.includes('appearance'), 'Appearance belongs in the account menu, not store settings')
})

test('settings sidebar items have unique labels and separate Domains from Cloud Billing', () => {
  const labels = extractValues(settingsSource, /\blabel:\s*__\('([^']+)'/g)
  assert.equal(new Set(labels).size, labels.length, `duplicate settings labels: ${labels.join(', ')}`)

  assert.match(settingsSource, /isCloudDomainsAvailable[\s\S]*?value:\s*'domains',\s*\n\s*group:\s*'store'/)
  assert.match(settingsSource, /isCloudBillingAvailable[\s\S]*?value:\s*'billing',\s*\n\s*group:\s*'system'/)
})

test('settings sidebar uses Lucide icons only and omits item count suffixes', () => {
  const sidebarBlock = dialogSource.match(/<SettingsSidebar[\s\S]*?<\/SettingsSidebar>/)?.[0] ?? ''
  assert.doesNotMatch(sidebarBlock, /ShippingIcon|moduleIcons/)
  assert.doesNotMatch(sidebarBlock, /tabular-nums/)
  assert.doesNotMatch(settingsSource, /moduleIcons/)
})

test('account menu exposes Appearance to both staff and admins through its standalone picker', () => {
  assert.match(accountSource, /openAppearancePicker/)
  assert.match(accountSource, /if \(!isAdmin\) return \[[^\n]*appearanceItem, languageItem, logoutItem\]/)
})

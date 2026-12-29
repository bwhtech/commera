import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadWithBoot } from '../helpers/loadWithBoot.js'

const ADMIN = { isAdmin: true, canBuildCustomPlugins: false, isMcpSettingsAvailable: false }
const BUILDER = { isAdmin: false, canBuildCustomPlugins: true, isMcpSettingsAvailable: false }
const STAFF = { isAdmin: false, canBuildCustomPlugins: false, isMcpSettingsAvailable: false }

const loadSettings = (boot) =>
  loadWithBoot('ia/settings.js', boot, {
    settingsRoute: 'export const settings = {}, openSettings = () => {}',
    cloudBilling: 'export const isCloudBillingAvailable = true',
    cloudDomains: 'export const isCloudDomainsAvailable = true',
    plugins: 'export const pluginSettingsTabs = () => []',
  })

const loadMenu = async (boot) => {
  const { useAccountMenu } = await loadWithBoot('data/account.js', boot, {
    settings: 'export const openSettings = () => {}',
    api: 'export const useMethodAction = () => ({})',
    appearancePicker: 'export const openAppearancePicker = () => {}',
    languagePicker: 'export const openLanguagePicker = () => {}',
    storefront: 'export const openStorefront = () => {}',
  })
  return useAccountMenu().map((item) => item.label)
}

test('a builder who is no admin has their profile and the Plugins tab, and Settings opens on Plugins', async () => {
  const { SETTINGS_TABS, SETTINGS_NAV_GROUPS } = await loadSettings(BUILDER)
  assert.deepEqual(SETTINGS_TABS.map((tab) => tab.value), ['profile', 'plugins'])
  assert.deepEqual(SETTINGS_NAV_GROUPS.map((group) => group.id), ['account', 'connections'])

  const { DEFAULT_SETTINGS_TAB } = await loadWithBoot('ia/settingsRoute.js', BUILDER, {})
  assert.equal(DEFAULT_SETTINGS_TAB, 'plugins')
})

test('other staff have only their profile', async () => {
  const { SETTINGS_TABS } = await loadSettings(STAFF)
  assert.deepEqual(SETTINGS_TABS.map((tab) => tab.value), ['profile'])
  const { DEFAULT_SETTINGS_TAB } = await loadWithBoot('ia/settingsRoute.js', STAFF, {})
  assert.equal(DEFAULT_SETTINGS_TAB, 'profile')
})

test('an admin keeps every tab and starts on General', async () => {
  const { SETTINGS_TABS } = await loadSettings(ADMIN)
  assert.ok(SETTINGS_TABS.length > 10)
  const { DEFAULT_SETTINGS_TAB } = await loadWithBoot('ia/settingsRoute.js', ADMIN, {})
  assert.equal(DEFAULT_SETTINGS_TAB, 'general')
})

test('the account menu offers Settings to an admin or a builder, and Profile to everyone', async () => {
  assert.deepEqual(await loadMenu(ADMIN), ['Profile', 'Settings', 'Appearance', 'Language', 'View storefront', 'Log out'])
  assert.deepEqual(await loadMenu(BUILDER), ['Profile', 'Settings', 'Appearance', 'Language', 'Log out'])
  assert.deepEqual(await loadMenu(STAFF), ['Profile', 'Appearance', 'Language', 'Log out'])
})

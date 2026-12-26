import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadWithBoot } from '../helpers/loadWithBoot.js'

const ADMIN = { isAdmin: true, canBuildCustomPlugins: false, canOpenSettings: true, isMcpSettingsAvailable: false }
const BUILDER = { isAdmin: false, canBuildCustomPlugins: true, canOpenSettings: true, isMcpSettingsAvailable: false }
const STAFF = { isAdmin: false, canBuildCustomPlugins: false, canOpenSettings: false, isMcpSettingsAvailable: false }

const loadSettings = (boot) =>
  loadWithBoot('ia/settings.js', boot, {
    settingsRoute: 'export const settings = {}, openSettings = () => {}',
    cloudBilling: 'export const isCloudBillingAvailable = true',
    cloudDomains: 'export const isCloudDomainsAvailable = true',
    plugins: 'export const pluginSettingsTabs = () => []',
  })

const loadMenu = async (boot, hostStub = 'export const hostBoot = {}, storesUrl = null, storefrontHref = (p) => p, logoutRedirectUrl = () => "/login"') => {
  const { useAccountMenu } = await loadWithBoot('data/account.js', boot, {
    settings: 'export const openSettings = () => {}',
    api: 'export const useMethodAction = () => ({})',
    appearancePicker: 'export const openAppearancePicker = () => {}',
    languagePicker: 'export const openLanguagePicker = () => {}',
    host: hostStub,
  })
  return useAccountMenu().map((item) => item.label)
}

test('a builder who is no admin has only the Plugins tab, and Settings opens on it', async () => {
  const { SETTINGS_TABS, SETTINGS_NAV_GROUPS } = await loadSettings(BUILDER)
  assert.deepEqual(SETTINGS_TABS.map((tab) => tab.value), ['plugins'])
  assert.deepEqual(SETTINGS_NAV_GROUPS.map((group) => group.id), ['connections'])

  const { DEFAULT_SETTINGS_TAB } = await loadWithBoot('ia/settingsRoute.js', BUILDER, {})
  assert.equal(DEFAULT_SETTINGS_TAB, 'plugins')
})

test('an admin keeps every tab and starts on General', async () => {
  const { SETTINGS_TABS } = await loadSettings(ADMIN)
  assert.ok(SETTINGS_TABS.length > 10)
  const { DEFAULT_SETTINGS_TAB } = await loadWithBoot('ia/settingsRoute.js', ADMIN, {})
  assert.equal(DEFAULT_SETTINGS_TAB, 'general')
})

test('the account menu offers Settings to an admin or a builder, and not to other staff', async () => {
  assert.deepEqual(await loadMenu(ADMIN), ['Settings', 'Appearance', 'Language', 'View storefront', 'Log out'])
  assert.deepEqual(await loadMenu(BUILDER), ['Settings', 'Appearance', 'Language', 'Log out'])
  assert.deepEqual(await loadMenu(STAFF), ['Appearance', 'Language', 'Log out'])
})

test('a mounted store adds Switch store to the account menu', async () => {
  const mounted = 'export const hostBoot = {}, storesUrl = "http://commera.localhost/stores", storefrontHref = (p) => p, logoutRedirectUrl = () => "/login"'
  assert.deepEqual(await loadMenu(ADMIN, mounted), [
    'Switch store',
    'Settings',
    'Appearance',
    'Language',
    'View storefront',
    'Log out',
  ])
})

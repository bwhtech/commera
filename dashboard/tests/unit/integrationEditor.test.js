import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { compileScript, parse } from '@vue/compiler-sfc'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

const moduleUrl = (code) => `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`
const vueUrl = import.meta.resolve('vue')
const stubUrl = moduleUrl(
  `export default { props: ['title', 'label', 'description', 'theme'], template: '<div>[{{ theme }}] {{ title }}{{ label }} {{ description }}<slot /><slot name="actions" /></div>' }`,
)
const __ = (message, args = []) => message.replace(/\{(\d+)\}/g, (match, index) => args[index])

async function loadComponent(file) {
  const source = await readFile(new URL(`../../src/components/settings/${file}`, import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const compiled = compileScript(descriptor, { id: `${file}-test`, inlineTemplate: true })
  let code = compiled.content.replaceAll('from "vue"', `from '${vueUrl}'`)
  code = code.replace(/import .* from '([^']+)'/g, (line, path) => {
    if (path === 'vue') return line.replace(path, vueUrl)
    if (path.endsWith('.vue')) return line.replace(path, stubUrl)
    if (path === 'frappe-ui') {
      return `import Stub from '${stubUrl}'; const Alert = Stub, Badge = Stub, Button = Stub, SettingsBody = Stub, Switch = Stub, toast = {}, dayjs = () => ({ fromNow: () => '5 minutes ago' })`
    }
    if (path.endsWith('/api')) return 'const wasAborted = () => false'
    if (path.endsWith('/errors')) return 'const errorMessage = (error) => error.message'
    if (path.endsWith('/translation')) return 'const __ = globalThis.translateForTest'
    return line
  })
  return (await import(moduleUrl(code))).default
}

globalThis.translateForTest = __
const IntegrationCard = await loadComponent('IntegrationCard.vue')
const IntegrationConfig = await loadComponent('IntegrationConfig.vue')

function render(component, props) {
  const app = createSSRApp(component, props)
  app.directive('scroll-fade', {})
  // IntegrationCard reads the global helper the app installs.
  app.config.globalProperties.__ = __
  return renderToString(app)
}

const testModeGroups = (value) => [{ label: 'API Keys', fields: [{ fieldname: 'test_mode', fieldtype: 'Check', value }] }]

const mpesa = (fields = {}) => ({
  kind: 'payment',
  slug: 'm_pesa',
  label: 'M-Pesa',
  available: true,
  enabled: true,
  missing: [],
  test_mode: true,
  can_test_connection: true,
  groups: testModeGroups(1),
  last_callback_at: null,
  logs_url: '/app/integration-request?status=Failed',
  readiness: [],
  ...fields,
})

test('a live gateway in test mode shows Test mode instead of Live', async () => {
  const testMode = await render(IntegrationCard, { card: mpesa() })
  assert.match(testMode, /Test mode/)
  assert.doesNotMatch(testMode, /Live/)

  const live = await render(IntegrationCard, { card: mpesa({ test_mode: false }) })
  assert.match(live, /Live/)
  assert.doesNotMatch(live, /Test mode/)
})

test('the test mode banner follows the form and shows for a payment gateway only', async () => {
  const banner = /Test mode is on\. Customers cannot pay with real money\./
  assert.match(await render(IntegrationConfig, { card: mpesa() }), banner)
  assert.doesNotMatch(await render(IntegrationConfig, { card: mpesa({ groups: testModeGroups(0) }) }), banner)
  assert.doesNotMatch(await render(IntegrationConfig, { card: mpesa({ kind: 'shipping' }) }), banner)
})

test('go-live warnings render as amber alerts', async () => {
  const html = await render(IntegrationConfig, {
    card: mpesa({ readiness: [{ title: 'Add a market that sells in KES.', description: 'M-Pesa takes only KES.' }] }),
  })
  assert.match(html, /\[amber\] Add a market that sells in KES\. M-Pesa takes only KES\./)
})

test('Test connection shows only when the card and the registry offer it', async () => {
  const testConnection = async () => ({ data: null, error: null })
  assert.match(await render(IntegrationConfig, { card: mpesa(), testConnection }), /Test connection/)
  assert.doesNotMatch(await render(IntegrationConfig, { card: mpesa() }), /Test connection/)
  assert.doesNotMatch(
    await render(IntegrationConfig, { card: mpesa({ can_test_connection: false }), testConnection }),
    /Test connection/,
  )
})

test('the editor names the last callback and links the error logs', async () => {
  const none = await render(IntegrationConfig, { card: mpesa() })
  assert.match(none, /No callback from M-Pesa yet\./)
  assert.match(none, /View error logs/)

  const recent = await render(IntegrationConfig, { card: mpesa({ last_callback_at: '2026-12-15 10:00:00' }) })
  assert.match(recent, /Last callback from M-Pesa: 5 minutes ago/)

  const shipping = await render(IntegrationConfig, { card: mpesa({ kind: 'shipping', logs_url: undefined }) })
  assert.doesNotMatch(shipping, /View error logs/)
})

test('the editor primary action reflects whether it is turning on or saving settings', async () => {
  assert.match(await render(IntegrationConfig, { card: mpesa(), turningOn: true }), /Save and turn on/)
  assert.match(await render(IntegrationConfig, { card: mpesa(), turningOn: false }), /Save settings/)
})

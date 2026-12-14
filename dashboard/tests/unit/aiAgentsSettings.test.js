import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { compileScript, parse } from '@vue/compiler-sfc'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

const source = await readFile(new URL('../../src/components/settings/AiAgentsSettings.vue', import.meta.url), 'utf8')
const { descriptor } = parse(source)
const compiled = compileScript(descriptor, { id: 'ai-agents-settings-test', inlineTemplate: true })
const moduleUrl = (code) => `data:text/javascript;base64,${Buffer.from(code).toString('base64')}`
const vueUrl = import.meta.resolve('vue')

function buildComponent(mcpData) {
  const frappeUiStub = moduleUrl(`
    export const Button = { props: ['label', 'href'], template: '<a v-if="href" :href="href">{{ label }}</a><button v-else>{{ label }}</button>' }
    export const SettingsBody = { template: '<div><slot /></div>' }
    export const SettingsRow = { props: ['title', 'description'], template: '<section><h3>{{ title }}</h3><p>{{ description }}</p><slot /></section>' }
    export const Switch = { props: ['modelValue', 'disabled'], template: '<input type="checkbox" :checked="modelValue" :disabled="disabled" />' }
    export const Textarea = { props: ['modelValue', 'placeholder', 'disabled'], template: '<textarea :value="modelValue" :placeholder="placeholder" :disabled="disabled"></textarea>' }
    export const TextInput = { props: ['modelValue', 'placeholder', 'disabled'], template: '<input :value="modelValue" :placeholder="placeholder" :disabled="disabled" />' }
    export const toast = { success() {}, error() {} }
  `)
  const headerStub = moduleUrl(
    `export default { props: ['title', 'description'], template: '<header><h2>{{ title }}</h2><p>{{ description }}</p><slot name="actions" /></header>' }`,
  )
  const stackedStub = moduleUrl(
    `export default { props: ['title', 'description'], template: '<section><h3>{{ title }}</h3><p>{{ description }}</p><slot /></section>' }`,
  )
  const emptyStub = moduleUrl(
    `export default { props: ['title', 'description'], template: '<div>{{ title }}|{{ description }}<slot /></div>' }`,
  )
  const apiStub = moduleUrl(`
    import { reactive } from '${vueUrl}'
    const initial = ${JSON.stringify(mcpData)}
    export const useAdminRead = () => reactive({ data: initial, loading: false, error: null, isFinished: true, reload() {} })
    export const useAdminAction = () => reactive({ loading: false, async submit(values) { return values } })
  `)
  const autosaveStub = moduleUrl(`
    import { ref } from '${vueUrl}'
    export function useSettingsAutosave() {
      const values = ref({})
      return { values, adopt(record) { values.value = { ...values.value, ...record } }, set() {}, commit() {} }
    }
  `)

  let code = compiled.content.replaceAll('from "vue"', `from '${vueUrl}'`).replaceAll("from 'vue'", `from '${vueUrl}'`)
  code = code.replace(/import .* from '([^']+)'/g, (line, path) => {
    if (path === 'frappe-ui') return line.replace(path, frappeUiStub)
    if (path.endsWith('SettingsPanelHeader.vue')) return line.replace(path, headerStub)
    if (path.endsWith('StackedSettingsRow.vue')) return line.replace(path, stackedStub)
    if (path.endsWith('.vue')) return line.replace(path, emptyStub)
    if (path.endsWith('/api')) return line.replace(path, apiStub)
    if (path.endsWith('/useSettingsAutosave')) return line.replace(path, autosaveStub)
    if (path.endsWith('/translation')) return 'const __ = (message) => message'
    return line
  })
  return import(moduleUrl(code)).then((mod) => mod.default)
}

test('shows MCP URL, guide link, server name, and agent instructions when enabled', async () => {
  const AiAgentsSettings = await buildComponent({
    enable_mcp: 1,
    server_name: 'Demo Store',
    default_server_name: 'demo_localhost',
    agent_instructions: 'Always check stock before promising delivery.',
    mcp_url: 'https://shop.example.com/api/v2/mcp',
    docs_url: 'https://docs.frappe.io/framework/guides-integration/mcp',
    can_write: true,
  })
  const app = createSSRApp(AiAgentsSettings, { active: true })
  app.config.globalProperties.__ = (message) => message
  app.directive('scroll-fade', {})

  const html = await renderToString(app)

  assert.match(html, /<h2>MCP<\/h2>/)
  assert.match(html, /https:\/\/docs\.frappe\.io\/framework\/guides-integration\/mcp/)
  assert.match(html, /MCP guide/)
  assert.match(html, /https:\/\/shop\.example\.com\/api\/v2\/mcp/)
  assert.match(html, /Copy/)
  assert.match(html, /Demo Store/)
  assert.match(html, /Always check stock before promising delivery\./)
})

test('hides connection details while MCP is turned off, keeping the guide link visible', async () => {
  const AiAgentsSettings = await buildComponent({
    enable_mcp: 0,
    server_name: '',
    default_server_name: 'demo_localhost',
    agent_instructions: '',
    mcp_url: 'https://shop.example.com/api/v2/mcp',
    docs_url: 'https://docs.frappe.io/framework/guides-integration/mcp',
    can_write: true,
  })
  const app = createSSRApp(AiAgentsSettings, { active: true })
  app.config.globalProperties.__ = (message) => message
  app.directive('scroll-fade', {})

  const html = await renderToString(app)

  assert.match(html, /Enable MCP/)
  assert.match(html, /MCP guide/)
  assert.doesNotMatch(html, /https:\/\/shop\.example\.com\/api\/v2\/mcp/)
  assert.doesNotMatch(html, /Agent instructions/)
})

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

function buildComponent(mcpState) {
  const frappeUiStub = moduleUrl(`
    export const Alert = { props: ['title', 'description'], template: '<aside>{{ title }}|{{ description }}</aside>' }
    export const Button = { props: ['label', 'href'], template: '<a v-if="href" :href="href">{{ label }}</a><button v-else>{{ label }}<slot /></button>' }
    export const SettingsBody = { template: '<div><slot /></div>' }
    export const SettingsRow = { props: ['title', 'description'], template: '<section><h3>{{ title }}</h3><p><slot name="description">{{ description }}</slot></p><slot /></section>' }
    export const Skeleton = { template: '<div data-skeleton></div>' }
    export const Switch = { props: ['modelValue', 'disabled'], template: '<input type="checkbox" :checked="modelValue" :disabled="disabled" />' }
    export const Textarea = { props: ['modelValue', 'placeholder', 'disabled'], template: '<textarea :value="modelValue" :placeholder="placeholder" :disabled="disabled"></textarea>' }
    export const TextInput = { props: ['modelValue', 'placeholder', 'disabled'], template: '<input :value="modelValue" :placeholder="placeholder" :disabled="disabled" />' }
  `)
  const headerStub = moduleUrl(
    `export default { props: ['title', 'description'], template: '<header><h2>{{ title }}</h2><p>{{ description }}</p><slot name="actions" /></header>' }`,
  )
  const stackedStub = moduleUrl(
    `export default { props: ['title', 'description'], template: '<section><h3>{{ title }}</h3><p><slot name="description">{{ description }}</slot></p><slot /></section>' }`,
  )
  const emptyStub = moduleUrl(
    `export default { props: ['title', 'description'], template: '<div>{{ title }}|{{ description }}<slot /></div>' }`,
  )
  const apiStub = moduleUrl(`
    import { reactive } from '${vueUrl}'
    const state = ${JSON.stringify(mcpState)}
    export const useAdminRead = () => reactive({ data: state.data ?? null, loading: Boolean(state.loading), error: state.error ?? null, isFinished: !state.loading, reload() {} })
    export const useAdminAction = () => reactive({ loading: false, async submit(values) { return values } })
  `)
  const autosaveStub = moduleUrl(`
    import { ref } from '${vueUrl}'
    export function useSettingsAutosave() {
      const values = ref({})
      const stored = ref({})
      return {
        values,
        stored,
        adopt(record) {
          values.value = { ...values.value, ...record }
          stored.value = { ...stored.value, ...record }
        },
        set() {},
        commit() {},
      }
    }
  `)
  const mobileStub = moduleUrl(`import { ref } from '${vueUrl}'; export const useIsMobile = () => ref(false)`)

  let code = compiled.content.replaceAll('from "vue"', `from '${vueUrl}'`).replaceAll("from 'vue'", `from '${vueUrl}'`)
  code = code.replace(/import .* from '([^']+)'/g, (line, path) => {
    if (path === 'frappe-ui') return line.replace(path, frappeUiStub)
    if (path.endsWith('SettingsPanelHeader.vue')) return line.replace(path, headerStub)
    if (path.endsWith('StackedSettingsRow.vue')) return line.replace(path, stackedStub)
    if (path.endsWith('.vue')) return line.replace(path, emptyStub)
    if (path.endsWith('/api')) return line.replace(path, apiStub)
    if (path.endsWith('/useSettingsAutosave')) return line.replace(path, autosaveStub)
    if (path.endsWith('/useIsMobile')) return line.replace(path, mobileStub)
    if (path.endsWith('/translation')) return 'const __ = (message) => message'
    return line
  })
  return import(moduleUrl(code)).then((mod) => mod.default)
}

async function renderPanel(mcpState) {
  const AiAgentsSettings = await buildComponent(mcpState)
  const app = createSSRApp(AiAgentsSettings, { active: true })
  app.config.globalProperties.__ = (message) => message
  app.directive('scroll-fade', {})
  return renderToString(app)
}

test('shows server URL, guide link, server name, and agent instructions when enabled', async () => {
  const html = await renderPanel({
    data: {
      enable_mcp: 1,
      server_name: 'Demo Store',
      default_server_name: 'demo_localhost',
      agent_instructions: 'Always check stock before promising delivery.',
      mcp_url: 'https://shop.example.com/api/v2/mcp',
      docs_url: 'https://docs.frappe.io/framework/guides-integration/mcp',
      can_write: true,
    },
  })

  assert.match(html, /<h2>AI agents<\/h2>/)
  assert.match(html, /Connect AI clients like Claude or ChatGPT to this site over MCP\./)
  assert.match(html, /Applies site-wide, including ERPNext\. Clients sign in with a user account and follow its permissions\. Turning this off disconnects them\./)
  assert.match(html, /Paste this into your AI client, then sign in with your account to grant access\./)
  assert.match(html, /Sent to every AI client that connects to this site\. Describe your store and workflows\. Do not include secrets\./)
  assert.match(html, /https:\/\/docs\.frappe\.io\/framework\/guides-integration\/mcp/)
  assert.match(html, /Setup guide/)
  assert.match(html, /https:\/\/shop\.example\.com\/api\/v2\/mcp/)
  assert.match(html, /Copy/)
  assert.match(html, /Demo Store/)
  assert.match(html, /Always check stock before promising delivery\./)
})

test('hides setup rows while MCP is off and shows a quiet enable hint', async () => {
  const html = await renderPanel({
    data: {
      enable_mcp: 0,
      server_name: '',
      default_server_name: 'demo_localhost',
      agent_instructions: '',
      mcp_url: 'https://shop.example.com/api/v2/mcp',
      docs_url: 'https://docs.frappe.io/framework/guides-integration/mcp',
      can_write: true,
    },
  })

  assert.match(html, /Enable MCP/)
  assert.match(html, /Setup guide/)
  assert.match(html, /Turn on to get your server URL/)
  assert.doesNotMatch(html, /https:\/\/shop\.example\.com\/api\/v2\/mcp/)
  assert.doesNotMatch(html, /Agent instructions/)
})

test('explains view-only access and keeps Copy available when user cannot write', async () => {
  const html = await renderPanel({
    data: {
      enable_mcp: 1,
      server_name: 'Demo Store',
      default_server_name: 'demo_localhost',
      agent_instructions: '',
      mcp_url: 'https://shop.example.com/api/v2/mcp',
      docs_url: 'https://docs.frappe.io/framework/guides-integration/mcp',
      can_write: false,
    },
  })

  assert.match(html, /View-only access/)
  assert.match(html, /Only a site admin can change these settings\. You can still copy the server URL\./)
  assert.match(html, /Applies site-wide, including ERPNext\. Clients sign in with a user account and follow its permissions\./)
  assert.doesNotMatch(html, /Turning this off disconnects them\./)
  assert.match(html, /Demo Store/)
  assert.match(html, /No agent instructions set\./)
  assert.match(html, /Copy/)
})

test('omits Copy promise and turn-on prompt when view-only user sees MCP off', async () => {
  const html = await renderPanel({
    data: {
      enable_mcp: 0,
      server_name: '',
      default_server_name: 'demo_localhost',
      agent_instructions: '',
      mcp_url: 'https://shop.example.com/api/v2/mcp',
      docs_url: 'https://docs.frappe.io/framework/guides-integration/mcp',
      can_write: false,
    },
  })

  assert.match(html, /View-only access/)
  assert.match(html, /Only a site admin can change these settings\./)
  assert.match(html, /MCP is off\. Ask a site admin to turn it on\./)
  assert.doesNotMatch(html, /You can still copy/)
  assert.doesNotMatch(html, /Turn on to get/)
})

test('renders inline Enable MCP row with switch skeleton while loading', async () => {
  const html = await renderPanel({ loading: true })

  assert.match(html, /Enable MCP/)
  assert.match(html, /data-skeleton/)
})

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Button, SettingsBody, SettingsRow, Switch, Textarea, TextInput, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import StackedSettingsRow from './StackedSettingsRow.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { __ } from '../../data/translation'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'

const MCP_FIELDS = ['enable_mcp', 'server_name', 'agent_instructions']
const DEFAULT_MCP_DOCS_URL = 'https://docs.frappe.io/framework/guides-integration/mcp'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const mcp = useAdminRead('ai_agents.get_ai_agent_settings', { immediate: false })
const save = useAdminAction('ai_agents.save_ai_agent_settings')

const { values, adopt, set, commit } = useSettingsAutosave(save, { preserveEdits: true })

const enabled = computed(() => Boolean(values.value.enable_mcp))
const isReadOnly = computed(() => !mcp.data?.can_write)
const docsUrl = computed(() => mcp.data?.docs_url || DEFAULT_MCP_DOCS_URL)

const copied = ref(false)
let copiedTimer = null

function pickMcpFields(record) {
  return Object.fromEntries(MCP_FIELDS.map((fieldname) => [fieldname, record[fieldname]]))
}

watch(
  () => mcp.data,
  (data) => data && adopt(pickMcpFields(data)),
  { immediate: true },
)

watch(
  () => props.active,
  (isActive) => isActive && !mcp.isFinished && mcp.reload(),
  { immediate: true },
)

// The clipboard is refused over plain http and in some embedded browsers, so show the URL on failure.
async function copyMcpUrl() {
  const url = mcp.data?.mcp_url
  if (!url) return
  try {
    await navigator.clipboard.writeText(url)
    copied.value = true
    clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => (copied.value = false), 2000)
    toast.success(__('MCP server URL copied'))
  } catch {
    toast.error(__('Could not copy the MCP server URL'), { description: url })
  }
}

onBeforeUnmount(() => clearTimeout(copiedTimer))
</script>

<template>
  <SettingsPanelHeader
    :title="__('AI agents')"
    :description="__('Connect AI clients such as Claude or ChatGPT to your store over MCP.')"
  >
    <template #actions>
      <Button
        :label="__('MCP guide')"
        icon-right="lucide-external-link"
        variant="subtle"
        :href="docsUrl"
      />
    </template>
  </SettingsPanelHeader>

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="mcp.error"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
      :description="__('MCP settings could not be read from System Settings.')"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="mcp.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="mcp.loading && !mcp.data" :rows="4" />

    <div v-else-if="mcp.data" class="divide-y divide-outline-gray-1">
      <SettingsRow
        :title="__('Enable MCP')"
        :description="__('Allow AI clients to sign in with OAuth and work on this store over MCP.')"
      >
        <Switch
          size="sm"
          :model-value="enabled"
          :disabled="isReadOnly || save.loading"
          @update:model-value="commit('enable_mcp', $event ? 1 : 0, __('MCP server'))"
        />
      </SettingsRow>

      <template v-if="enabled">
        <div class="space-y-1.5 py-3.5">
          <p class="text-sm font-medium text-ink-gray-6">{{ __('MCP server URL') }}</p>
          <div class="flex items-center gap-2">
            <code
              dir="ltr"
              class="min-w-0 flex-1 truncate rounded-4 bg-surface-gray-2 px-2.5 py-1.5 font-mono text-sm text-ink-gray-8"
            >{{ mcp.data.mcp_url }}</code>
            <Button
              :icon-left="copied ? 'lucide-check' : 'lucide-copy'"
              :label="copied ? __('Copied') : __('Copy')"
              @click="copyMcpUrl"
            />
          </div>
          <p class="text-p-sm text-ink-gray-5">
            {{ __('Add this URL as a remote MCP server in your AI client. It opens this site to sign in and ask for access.') }}
          </p>
        </div>

        <SettingsRow
          :title="__('Server name')"
          :description="__('Name shown to AI clients. Defaults to the site host name.')"
        >
          <TextInput
            :model-value="values.server_name"
            class="w-full sm:w-72"
            :placeholder="mcp.data.default_server_name"
            :disabled="isReadOnly"
            @update:model-value="set('server_name', $event)"
            @change="commit('server_name', $event.target.value, __('Server name'))"
          />
        </SettingsRow>

        <StackedSettingsRow
          :title="__('Agent instructions')"
          :description="__('Tell AI agents what this store is for and how your team uses it. Agents receive this text when they connect.')"
        >
          <Textarea
            :model-value="values.agent_instructions"
            :rows="6"
            :placeholder="__('For example: shipping policies, return rules, or how your team handles orders.')"
            :disabled="isReadOnly"
            @update:model-value="set('agent_instructions', $event)"
            @change="commit('agent_instructions', $event.target.value, __('Agent instructions'))"
          />
        </StackedSettingsRow>
      </template>
    </div>
  </SettingsBody>
</template>

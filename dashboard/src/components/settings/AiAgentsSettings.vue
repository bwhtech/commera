<script setup>
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import { Alert, Button, SettingsBody, SettingsRow, Skeleton, Switch, Textarea, TextInput } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import StackedSettingsRow from './StackedSettingsRow.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { __ } from '../../data/translation'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'
import { useIsMobile } from '../../utils/useIsMobile'

const MCP_FIELDS = ['enable_mcp', 'server_name', 'agent_instructions']
const DEFAULT_MCP_DOCS_URL = 'https://docs.frappe.io/framework/guides-integration/mcp'

const props = defineProps({
  active: { type: Boolean, default: false },
})

// quiet: the inline Alert owns read errors so the user is never double-notified with a toast.
const mcp = useAdminRead('ai_agents.get_ai_agent_settings', { immediate: false, quiet: true })
const save = useAdminAction('ai_agents.save_ai_agent_settings')

const { values, stored, adopt, set, commit } = useSettingsAutosave(save, { preserveEdits: true })
const isMobile = useIsMobile()

const initialLoading = computed(() => mcp.loading && !mcp.data)
// Drive switch and setup rows together from confirmed state so they never disagree during a write.
const confirmedEnabled = computed(() => Boolean(stored.value.enable_mcp))
const isReadOnly = computed(() => Boolean(mcp.data && !mcp.data.can_write))
const docsUrl = computed(() => mcp.data?.docs_url || DEFAULT_MCP_DOCS_URL)

const toggling = ref(false)
const pendingTarget = ref(null)
const hasToggled = ref(false)
const copied = ref(false)
const copyFailed = ref(false)
let copiedTimer = null

const enableDescriptionId = useId()
const urlDescriptionId = useId()

const enableDescription = computed(() =>
  confirmedEnabled.value && !isReadOnly.value
    ? __('Applies site-wide, including ERPNext. Clients sign in with a user account and follow its permissions. Turning this off disconnects them.')
    : __('Applies site-wide, including ERPNext. Clients sign in with a user account and follow its permissions.'),
)

const readOnlyDescription = computed(() =>
  confirmedEnabled.value && mcp.data?.mcp_url
    ? __('Only a site admin can change these settings. You can still copy the server URL.')
    : __('Only a site admin can change these settings.'),
)

const toggleStatus = computed(() => {
  if (!toggling.value) return ''
  return pendingTarget.value ? __('Turning on…') : __('Turning off…')
})

const retryAction = computed(() => ({
  label: __('Try again'),
  loading: mcp.loading,
  class: 'touch-manipulation max-sm:h-11',
  onClick: () => mcp.reload(),
}))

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

function resetCopyState() {
  clearTimeout(copiedTimer)
  copied.value = false
  copyFailed.value = false
}

async function toggleMcp(next) {
  if (isReadOnly.value || toggling.value) return
  resetCopyState()
  hasToggled.value = true
  toggling.value = true
  pendingTarget.value = Boolean(next)
  try {
    await commit('enable_mcp', next ? 1 : 0, __('MCP server'))
  } finally {
    toggling.value = false
    pendingTarget.value = null
  }
}

async function copyMcpUrl() {
  const url = mcp.data?.mcp_url
  if (!url) return
  copyFailed.value = false
  try {
    await navigator.clipboard.writeText(url)
    copied.value = true
    clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => (copied.value = false), 2000)
  } catch {
    clearTimeout(copiedTimer)
    copied.value = false
    copyFailed.value = true
  }
}

function selectUrl(event) {
  const range = document.createRange()
  range.selectNodeContents(event.currentTarget)
  const selection = window.getSelection()
  selection?.removeAllRanges()
  selection?.addRange(range)
}

onBeforeUnmount(() => clearTimeout(copiedTimer))
</script>

<template>
  <SettingsPanelHeader
    :title="__('AI agents')"
    :description="__('Connect AI clients like Claude or ChatGPT to this site over MCP.')"
  >
    <template #actions>
      <Button
        :label="__('Setup guide')"
        icon-right="lucide-external-link"
        variant="ghost"
        class="touch-manipulation -me-2.5 -mt-1 max-sm:-mt-2.5 max-sm:h-11"
        :href="docsUrl"
      />
    </template>
  </SettingsPanelHeader>

  <SettingsBody v-scroll-fade>
    <div v-if="mcp.error && !mcp.data" class="py-3.5">
      <Alert
        theme="red"
        :title="__('Could not load MCP settings')"
        :description="__('Your settings are unchanged. Check your connection and try again.')"
        :primary-action="retryAction"
      />
    </div>

    <div v-else :aria-busy="initialLoading">
      <div v-if="isReadOnly" class="py-3.5">
        <Alert
          theme="gray"
          icon="lucide-lock"
          :title="__('View-only access')"
          :description="readOnlyDescription"
        />
      </div>

      <SettingsRow :title="__('Enable MCP')">
        <template #description>
          <span :id="enableDescriptionId">{{ enableDescription }}</span>
        </template>
        <div class="relative flex items-center">
          <Skeleton v-if="initialLoading" class="h-5 w-8 rounded-full bg-surface-gray-3 sm:h-4 sm:w-[26px]" />
          <Switch
            v-else
            class="mcp-switch"
            :size="isMobile ? 'md' : 'sm'"
            :model-value="confirmedEnabled"
            :disabled="isReadOnly"
            :aria-busy="toggling"
            :aria-describedby="enableDescriptionId"
            @update:model-value="toggleMcp"
          />
          <span
            v-if="toggleStatus"
            role="status"
            class="pointer-events-none absolute top-full end-0 mt-1 max-w-28 truncate text-xs text-ink-gray-6"
          >
            {{ toggleStatus }}
          </span>
        </div>
      </SettingsRow>

      <div v-if="initialLoading" class="pt-1 pb-3.5">
        <Skeleton class="h-4 w-64 max-w-full rounded-3 bg-surface-gray-2" />
      </div>

      <Transition name="mcp-reveal" mode="out-in" :css="hasToggled">
        <div
          v-if="!initialLoading && confirmedEnabled"
          key="enabled"
          class="divide-y divide-outline-gray-1 border-t border-outline-gray-1"
        >
          <StackedSettingsRow :title="__('Server URL')">
            <template #description>
              <span :id="urlDescriptionId">{{ __('Paste this into your AI client, then sign in with your account to grant access.') }}</span>
            </template>
            <div v-if="mcp.data?.mcp_url" class="flex flex-col gap-2 sm:flex-row sm:items-center">
              <code
                dir="ltr"
                tabindex="0"
                :aria-describedby="urlDescriptionId"
                class="mcp-url flex min-h-8 min-w-0 flex-1 select-all items-center rounded-4 border border-outline-gray-2 bg-surface-gray-1 px-2.5 py-1.5 text-sm leading-5 text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 dark:bg-surface-base"
                @focus="selectUrl"
              >{{ mcp.data.mcp_url }}</code>
              <Button
                size="md"
                variant="subtle"
                class="mcp-copy-btn touch-manipulation w-full shrink-0 justify-center max-sm:h-11 sm:w-auto sm:min-w-[6rem]"
                @click="copyMcpUrl"
              >
                <template #prefix>
                  <span class="relative inline-flex size-4 items-center justify-center" aria-hidden="true">
                    <span
                      class="lucide-copy absolute size-4 transition-[opacity,transform] duration-150 ease-out-strong motion-reduce:scale-100"
                      :class="copied ? 'scale-75 opacity-0' : 'scale-100 opacity-100'"
                    />
                    <span
                      class="lucide-check absolute size-4 text-ink-green-6 transition-[opacity,transform] duration-150 ease-out-strong motion-reduce:scale-100"
                      :class="copied ? 'scale-100 opacity-100' : 'scale-75 opacity-0'"
                    />
                  </span>
                </template>
                {{ copied ? __('Copied') : __('Copy') }}
              </Button>
            </div>
            <p v-else class="text-base text-ink-gray-6">
              {{ __('Server URL unavailable. Reload the page to try again.') }}
            </p>
            <p v-if="copyFailed" role="alert" class="mt-1.5 text-sm text-ink-gray-6">
              {{ __('Select the URL to copy it.') }}
            </p>
            <span class="sr-only" aria-live="polite">{{ copied ? __('Server URL copied') : '' }}</span>
          </StackedSettingsRow>

          <StackedSettingsRow
            :title="__('Server name')"
            :description="__('Shown in AI clients.')"
          >
            <p v-if="isReadOnly" class="text-base leading-6 text-ink-gray-8">
              {{ values.server_name || mcp.data?.default_server_name }}
            </p>
            <TextInput
              v-else
              :model-value="values.server_name"
              class="mcp-input w-full sm:w-72"
              :placeholder="mcp.data?.default_server_name"
              @update:model-value="set('server_name', $event)"
              @change="commit('server_name', $event.target.value, __('Server name'))"
            />
          </StackedSettingsRow>

          <StackedSettingsRow
            :title="__('Agent instructions')"
            :description="__('Sent to every AI client that connects to this site. Describe your store and workflows. Do not include secrets.')"
          >
            <template v-if="isReadOnly">
              <p v-if="values.agent_instructions" class="whitespace-pre-wrap text-base leading-6 text-ink-gray-8">
                {{ values.agent_instructions }}
              </p>
              <p v-else class="text-base text-ink-gray-6">
                {{ __('No agent instructions set.') }}
              </p>
            </template>
            <Textarea
              v-else
              :model-value="values.agent_instructions"
              class="mcp-input resize-none [&_textarea]:resize-none"
              :rows="4"
              :placeholder="__('For example: shipping policies, return rules, or how your team handles orders.')"
              @update:model-value="set('agent_instructions', $event)"
              @change="commit('agent_instructions', $event.target.value, __('Agent instructions'))"
            />
          </StackedSettingsRow>
        </div>

        <p
          v-else-if="!initialLoading && !toggling"
          key="disabled"
          class="pt-1 pb-3.5 text-base leading-5 text-ink-gray-6"
        >
          {{
            isReadOnly
              ? __('MCP is off. Ask a site admin to turn it on.')
              : __('Turn on to get your server URL and configure agent instructions.')
          }}
        </p>
      </Transition>
    </div>
  </SettingsBody>
</template>

<style scoped>
.mcp-url {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  overflow-wrap: anywhere;
}

.mcp-copy-btn {
  transition-property: transform, background-color, color, border-color;
  transition-duration: 140ms;
  transition-timing-function: theme('transitionTimingFunction.out-strong');
}

.mcp-copy-btn:active {
  transform: scale(0.97);
}

.mcp-reveal-enter-active {
  transition: opacity 200ms theme('transitionTimingFunction.out-strong'), transform 200ms theme('transitionTimingFunction.out-strong');
}

.mcp-reveal-leave-active {
  transition: opacity 140ms theme('transitionTimingFunction.out-strong'), transform 140ms theme('transitionTimingFunction.out-strong');
}

.mcp-reveal-enter-from,
.mcp-reveal-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@media (pointer: coarse) {
  .mcp-input :deep(input),
  .mcp-input :deep(textarea) {
    font-size: 16px;
  }

  .mcp-input :deep(input) {
    min-height: 44px;
  }

  /* Expand the switch's own clickable box to 44x44px while keeping its compact track. */
  .mcp-switch :deep([role='switch']) {
    position: relative;
  }

  .mcp-switch :deep([role='switch']::after) {
    content: '';
    position: absolute;
    inset: -12px -6px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .mcp-copy-btn,
  .mcp-reveal-enter-active,
  .mcp-reveal-leave-active {
    transition-duration: 120ms;
  }

  .mcp-copy-btn:active,
  .mcp-reveal-enter-from,
  .mcp-reveal-leave-to {
    transform: none;
  }
}
</style>

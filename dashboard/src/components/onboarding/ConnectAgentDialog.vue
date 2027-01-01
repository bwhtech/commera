<script setup>
import { ref, shallowRef, watch } from 'vue'
import { useTimeoutFn } from '@vueuse/core'
import { Button, Dialog } from 'frappe-ui'
import chatgpt from '../../assets/agents/chatgpt.svg'
import claude from '../../assets/agents/claude.svg'
import antigravity from '../../assets/agents/antigravity.svg'
import { useAdminRead } from '../../data/api'
import { __ } from '../../data/translation'

const agents = [
  {
    name: 'ChatGPT',
    logo: chatgpt,
    prompt: __('Connect my Commera store to ChatGPT by adding this MCP server as a plugin.'),
    docs: 'https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt',
    steps: [
      __('In ChatGPT on the web, open Plugins → + → Add custom MCP server.'),
      __('Name it Commera, paste the URL under Connection, and choose OAuth.'),
      __('Review the warning. If you agree, check the box and select Create as a plugin. Review the tools and install the plugin.'),
    ],
  },
  {
    name: 'Claude',
    logo: claude,
    prompt: __('Add my Commera store to Claude as a web connector using this MCP server.'),
    docs: 'https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities',
    steps: [
      __('In Claude, open Connectors → Add → Custom → Web.'),
      __('Name it Commera, paste the URL, and select Continue. Review the authentication settings and select Continue again.'),
      __('Choose Sign in now, select Add, and sign in to Commera.'),
    ],
  },
  {
    name: 'Antigravity',
    logo: antigravity,
    prompt: __('Connect my Commera store to Antigravity by adding this remote MCP server.'),
    docs: 'https://antigravity.google/docs/mcp/#add-a-custom-remote-server',
    steps: [
      __('In the Antigravity App, open Plugins → Installed. Under MCP Servers, select Add MCP Server → + Custom.'),
      __('Paste the URL in Server URL, select Continue, and confirm the name.'),
      __('Leave OAuth on Automatic, select Add, then choose Authenticate and sign in to Commera.'),
    ],
  },
]

const docsUrl = 'https://docs.bwh.tech/commera'
const docsLabel = __('See the Commera docs at')
const approval = __('Use OAuth and let me approve access. If you can’t add it directly, guide me through setup one step at a time.')
const manual = ref(false)
const agent = shallowRef(agents[0])
const open = ref(false)
const url = ref('')
// This optional prompt never turns on site-wide access or blocks Home if settings are unavailable.
useAdminRead('ai_agents.get_ai_agent_settings', {
  quiet: true,
  onSuccess(settings) {
    if (settings?.enable_mcp && settings.mcp_url) {
      url.value = settings.mcp_url
      open.value = true
    }
  },
})

const copied = ref('')
const copyFailed = ref(false)
const { start: resetCopied } = useTimeoutFn(() => (copied.value = ''), 2000, { immediate: false })

watch([agent, manual], () => {
  copied.value = ''
  copyFailed.value = false
})

async function copy(kind) {
  const text = kind === 'prompt'
    ? [agent.value.prompt, url.value, approval, `${docsLabel} ${docsUrl}`].join('\n\n')
    : url.value
  try {
    await navigator.clipboard.writeText(text)
    copyFailed.value = false
    copied.value = kind
    resetCopied()
  } catch {
    copied.value = ''
    copyFailed.value = true
  }
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Let your agent do the work')" size="lg">
    <p class="-mt-4 text-p-base text-ink-gray-6">
      {{ manual ? __('Choose your agent for setup instructions.') : __('Choose your agent, then paste the prompt into a new chat.') }}
    </p>
    <div class="mt-4 grid grid-cols-3 gap-2 sm:gap-3" role="group" :aria-label="__('AI agents')">
      <Button
        v-for="option in agents"
        :key="option.name"
        variant="ghost"
        class="relative !h-20 !rounded-5 border !px-0"
        :class="agent === option
          ? 'border-outline-orange-3 !bg-surface-orange-1'
          : 'border-outline-gray-2'"
        :aria-pressed="agent === option"
        @click="agent = option"
      >
        <span v-if="agent === option" class="absolute end-2 top-2 size-1.5 rounded-full bg-surface-orange-6" />
        <span class="flex flex-col items-center gap-2 text-sm-medium text-ink-gray-9 max-sm:text-xs-medium">
          <img :src="option.logo" alt="" class="size-7" :class="{ 'dark:invert': option.logo === chatgpt }" />
          {{ option.name }}
        </span>
      </Button>
    </div>

    <div v-if="!manual" class="mt-4 rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-3 sm:p-4">
      <div class="space-y-2.5 text-sm leading-5 text-ink-gray-8" aria-live="polite" aria-atomic="true">
        <!-- Overlap all three introductions to reserve space for the longest translation. -->
        <p class="grid">
          <span
            v-for="option in agents"
            :key="option.name"
            class="col-start-1 row-start-1"
            :class="{ invisible: option !== agent }"
          >{{ option.prompt }}</span>
        </p>
        <code dir="ltr" tabindex="0" class="block w-fit max-w-full select-all rounded-3 bg-surface-gray-2 px-2 py-1 font-mono text-xs leading-5 [overflow-wrap:anywhere]">{{ url }}</code>
        <p>{{ approval }}</p>
        <p class="text-ink-gray-6">
          {{ docsLabel }}
          <a :href="docsUrl" target="_blank" rel="noopener noreferrer" class="text-ink-gray-8 underline underline-offset-2 [overflow-wrap:anywhere]">{{ docsUrl }}</a>
        </p>
      </div>
      <div class="mt-4 grid grid-cols-[1.2fr_1fr] gap-2 max-[350px]:grid-cols-1">
        <Button
          variant="solid"
          size="lg"
          class="max-sm:!h-11 max-sm:!px-1"
          :icon-left="copied === 'prompt' ? 'lucide-check' : 'lucide-copy'"
          :label="copied === 'prompt' ? __('Prompt copied') : __('Copy prompt')"
          aria-live="polite"
          @click="copy('prompt')"
        />
        <Button
          variant="outline"
          size="lg"
          class="max-sm:!h-11 max-sm:!px-1"
          :icon-left="copied === 'url' ? 'lucide-check' : 'lucide-link'"
          :label="copied === 'url' ? __('URL copied') : __('Copy URL')"
          aria-live="polite"
          @click="copy('url')"
        />
      </div>
    </div>
    <template v-else>
      <p class="mb-2 mt-5 text-sm-medium text-ink-gray-8">{{ __('MCP server URL') }}</p>
      <div class="flex flex-col gap-2 rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-2 sm:flex-row sm:items-center sm:ps-3">
        <code dir="ltr" tabindex="0" class="min-w-0 flex-1 select-all text-start font-mono text-sm leading-5 text-ink-gray-8 [overflow-wrap:anywhere] max-sm:text-xs">{{ url }}</code>
        <Button
          variant="solid"
          size="md"
          class="shrink-0 sm:min-w-28 max-sm:h-11"
          :icon-left="copied === 'url' ? 'lucide-check' : 'lucide-copy'"
          :label="copied === 'url' ? __('URL copied') : __('Copy URL')"
          aria-live="polite"
          @click="copy('url')"
        />
      </div>
      <div aria-live="polite" aria-atomic="true">
        <ol class="mt-4 space-y-2 text-sm leading-5 text-ink-gray-7">
          <li v-for="(_, index) in agent.steps" :key="index" class="flex items-baseline gap-2">
            <span aria-hidden="true" class="grid size-5 shrink-0 place-items-center rounded-full bg-surface-gray-2 text-xs-medium">{{ index + 1 }}</span>
            <!-- Share a grid cell so each row fits its longest translation at the current width. -->
            <span class="grid min-w-0 flex-1">
              <span
                v-for="option in agents"
                :key="option.name"
                class="col-start-1 row-start-1"
                :class="{ invisible: option !== agent }"
              >{{ option.steps[index] }}</span>
            </span>
          </li>
        </ol>
        <Button
          variant="ghost"
          class="-ms-2 mt-2 max-sm:h-11"
          :href="agent.docs"
          :label="__('{0} setup guide', [agent.name])"
          icon-left="lucide-external-link"
        />
      </div>
    </template>
    <p v-if="copyFailed" role="alert" class="mt-2 text-sm text-ink-gray-6">{{ __('Select the text and copy it manually.') }}</p>
    <div class="mt-3 flex items-center justify-between gap-2 border-t border-outline-gray-2 pt-3">
      <Button
        variant="ghost"
        class="-ms-2 max-sm:h-11"
        :label="manual ? __('Use a setup prompt') : __('Set up manually')"
        icon-right="lucide-chevron-right"
        @click="manual = !manual"
      />
      <Button variant="ghost" class="-me-2 shrink-0 max-sm:h-11" :label="__('Not now')" @click="open = false" />
    </div>
  </Dialog>
</template>

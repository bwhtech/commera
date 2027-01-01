<script setup>
import { ref, shallowRef, watch } from 'vue'
import { createReusableTemplate, useTimeoutFn } from '@vueuse/core'
import { Button } from 'frappe-ui'
import { DialogDescription } from 'reka-ui'
import DialogShell from '../DialogShell.vue'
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
      __('On the web, open **Plugins**, click the plus button and choose **Add custom MCP server**.'),
      __('Name it Commera, paste the URL under **Connection** and choose **OAuth**.'),
      __('If you accept the warning, tick the box and select **Create as a plugin**. Review the tools, then install.'),
    ],
  },
  {
    name: 'Claude',
    logo: claude,
    prompt: __('Add my Commera store to Claude as a web connector using this MCP server.'),
    docs: 'https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities',
    steps: [
      __('In Claude, open **Connectors** and select **Add**. Choose **Custom**, then **Web**.'),
      __('Name it Commera, paste the URL and select **Continue**. Check sign-in settings.'),
      __('Select **Continue**, then **Sign in now**. Choose **Add** and sign in to Commera.'),
    ],
  },
  {
    name: 'Antigravity',
    logo: antigravity,
    prompt: __('Connect my Commera store to Antigravity by adding this remote MCP server.'),
    docs: 'https://antigravity.google/docs/mcp/#add-a-custom-remote-server',
    steps: [
      __('In **Plugins**, open **Installed**. Select **Add MCP Server**, then **+ Custom**.'),
      __('Paste the URL into **Server URL**, select **Continue** and confirm the name.'),
      __('Keep OAuth on **Automatic**. Select **Add**, then **Authenticate** and sign in to Commera.'),
    ],
  },
]

const docsUrl = 'https://docs.bwh.tech/commera'
const docsLabel = __('Commera docs')
const approval = __('Use OAuth and let me approve access. If you can’t connect directly, walk me through setup.')
const [DefineServerUrl, ServerUrl] = createReusableTemplate()
const shell = ref(null)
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
const copyError = ref('')
const { start: resetCopied } = useTimeoutFn(() => (copied.value = ''), 2000, { immediate: false })

watch(manual, () => shell.value?.scrollToTop(), { flush: 'post' })

watch([agent, manual], () => {
  copied.value = ''
  copyError.value = ''
})

async function copy(kind) {
  const selected = agent.value
  const mode = manual.value
  const text = kind === 'prompt'
    ? [agent.value.prompt, url.value, approval, `${docsLabel} ${docsUrl}`].join('\n\n')
    : url.value
  let success = false
  try {
    await navigator.clipboard.writeText(text)
    success = true
  } catch {
    // Keep the text selectable when the browser denies clipboard access.
  }
  if (agent.value !== selected || manual.value !== mode) return
  copied.value = success ? kind : ''
  copyError.value = success ? '' : kind === 'prompt'
    ? __('Select the prompt and copy it manually.')
    : __('Select the URL and copy it manually.')
  if (success) resetCopied()
}
</script>

<template>
  <DialogShell ref="shell" v-model:open="open" :title="__('Let your agent do the work')" size="lg" :footer-divider="false">
    <template #header>
      <DialogDescription v-if="copyError" role="alert" class="mt-1 text-p-base text-ink-red-6">
        {{ copyError }}
      </DialogDescription>
      <DialogDescription v-else class="mt-1 text-p-base text-ink-gray-6">
        {{ manual ? __('Follow these steps in your agent.') : __('Paste the prompt into a new chat.') }}
      </DialogDescription>
    </template>

    <div class="grid grid-cols-3 gap-2 sm:gap-3" role="group" :aria-label="__('AI agents')">
      <Button
        v-for="option in agents"
        :key="option.name"
        variant="ghost"
        class="relative !h-[4.5rem] !rounded-5 border !px-0 sm:!h-20 motion-safe:transition-transform motion-safe:duration-150 motion-safe:active:scale-[0.97]"
        :class="agent === option
          ? 'border-outline-orange-4 !bg-surface-orange-1'
          : 'border-outline-gray-2'"
        :aria-pressed="agent === option"
        @click="agent = option"
      >
        <span
          aria-hidden="true"
          class="absolute end-1.5 top-1.5 grid size-4 place-items-center rounded-full bg-surface-orange-8 text-ink-base motion-safe:transition-opacity motion-safe:duration-150"
          :class="agent === option ? 'opacity-100' : 'opacity-0'"
        >
          <span class="lucide-check size-3.5" />
        </span>
        <span class="flex flex-col items-center gap-2 text-sm-medium text-ink-gray-9 max-sm:text-xs-medium">
          <img :src="option.logo" alt="" class="size-7" :class="{ 'dark:invert': option.logo === chatgpt }" />
          {{ option.name }}
        </span>
      </Button>
    </div>

    <DefineServerUrl>
      <div class="flex items-center gap-1 rounded-4 border border-outline-gray-2 bg-surface-base ps-3 pe-1">
        <code dir="ltr" tabindex="0" class="min-w-0 flex-1 select-all py-2 font-mono text-xs leading-5 [overflow-wrap:anywhere]">
          <template v-for="(part, index) in url.split('/')" :key="index"><wbr v-if="index > 2">{{ index ? '/' + part : part }}</template>
        </code>
        <Button
          variant="ghost"
          class="shrink-0 self-start !text-ink-gray-6 max-sm:!size-11 sm:my-1"
          :icon="copied === 'url' ? 'lucide-check' : 'lucide-copy'"
          :label="copied === 'url' ? __('URL copied') : __('Copy URL')"
          :tooltip="copied === 'url' ? __('URL copied') : __('Copy URL')"
          @click="copy('url')"
        />
        <span class="sr-only" aria-live="polite">{{ copied === 'url' ? __('URL copied') : '' }}</span>
      </div>
    </DefineServerUrl>

    <!-- The longest guide sets the height. Only the visible mode participates in focus and selection. -->
    <div class="mt-4 grid grid-cols-1 text-p-base text-ink-gray-8">
      <div
        class="col-start-1 row-start-1 flex flex-col justify-between gap-3 rounded-5 bg-surface-gray-1 p-3 sm:p-4"
        :class="{ invisible: manual }"
        :inert="manual"
      >
        <p class="grid" aria-live="polite" aria-atomic="true">
          <span
            v-for="option in agents"
            :key="option.name"
            class="col-start-1 row-start-1"
            :class="{ invisible: option !== agent }"
          >{{ option.prompt }}</span>
        </p>
        <ServerUrl />
        <p>{{ approval }}</p>
        <p class="flex flex-wrap items-baseline gap-x-1 text-sm leading-5 text-ink-gray-7">
          <bdi>{{ docsLabel }}</bdi>
          <a dir="ltr" :href="docsUrl" target="_blank" rel="noopener noreferrer" class="underline underline-offset-2 [overflow-wrap:anywhere]">{{ docsUrl }}</a>
        </p>
      </div>
      <div class="col-start-1 row-start-1" :class="{ invisible: !manual }" :inert="!manual">
        <p class="mb-2 text-sm-medium">{{ __('MCP server URL') }}</p>
        <ServerUrl />
        <ol class="mt-3 space-y-2.5 text-ink-gray-7" aria-live="polite" aria-atomic="true">
          <li v-for="(_, index) in agent.steps" :key="index" class="flex items-baseline gap-2.5">
            <span aria-hidden="true" class="grid size-5 shrink-0 place-items-center rounded-full bg-surface-gray-2 text-xs-medium">{{ index + 1 }}</span>
            <span class="grid min-w-0 flex-1">
              <span
                v-for="option in agents"
                :key="option.name"
                class="col-start-1 row-start-1"
                :class="{ invisible: option !== agent }"
              >
                <span
                  v-for="(part, i) in option.steps[index].split('**')"
                  :key="i"
                  :class="{ 'font-semibold text-ink-gray-9': i % 2 }"
                >{{ part }}</span>
              </span>
            </span>
          </li>
        </ol>
      </div>
    </div>

    <template #footer>
      <div aria-hidden="true" class="pointer-events-none absolute inset-x-0 bottom-full h-5 bg-gradient-to-t from-surface-base sm:hidden" />
      <Button
        v-if="!manual"
        variant="solid"
        size="lg"
        class="w-full max-sm:!h-11"
        :icon-left="copied === 'prompt' ? 'lucide-check' : 'lucide-copy'"
        :label="copied === 'prompt' ? __('Prompt copied') : __('Copy prompt')"
        aria-live="polite"
        @click="copy('prompt')"
      />
      <Button
        v-else
        variant="outline"
        size="lg"
        class="w-full max-sm:!h-11"
        :href="agent.docs"
        :label="__('{0} setup guide', [agent.name])"
        icon-right="lucide-external-link"
      />
      <div class="mt-2 flex items-center justify-between gap-2">
        <Button
          variant="ghost"
          class="-ms-2 max-sm:!h-11 rtl:[&_.lucide-chevron-left]:rotate-180 rtl:[&_.lucide-chevron-right]:rotate-180"
          :label="manual ? __('Use a setup prompt') : __('Set up manually')"
          :icon-left="manual ? 'lucide-chevron-left' : undefined"
          :icon-right="manual ? undefined : 'lucide-chevron-right'"
          @click="manual = !manual"
        />
        <Button variant="ghost" class="-me-2 max-sm:!h-11" :label="__('Not now')" @click="open = false" />
      </div>
    </template>
  </DialogShell>
</template>

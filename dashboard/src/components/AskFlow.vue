<script setup>
import { ref } from 'vue'
import FlowIcon from './FlowIcon.vue'
import { trySubmit, useMethodAction } from '../data/api'
import { canUseFlow } from '../data/boot'
import { settings } from '../ia/settings'
import { __ } from '../data/translation'

const props = defineProps({
  prompt: { type: String, required: true },
})

const sending = ref(false)
const sessionAction = useMethodAction('frappe.flow.api.api.create_session')
const runAction = useMethodAction('frappe.flow.api.api.run')

async function ask() {
  if (sending.value) return
  sending.value = true
  try {
    const started =
      (await trySubmit(sessionAction, {})) &&
      (await trySubmit(runAction, { session: sessionAction.data.name, message: props.prompt }))
    // Flow's panel sits under the page's dialogs, so Settings closes before it opens.
    settings.open = false
    window.flow?.open({ session: started ? sessionAction.data.name : undefined })
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <button
    v-if="canUseFlow"
    type="button"
    class="inline-flex min-h-7 items-center gap-1.5 rounded-1 text-base text-ink-gray-6 transition-colors hover:text-ink-gray-9 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 disabled:text-ink-gray-4 max-sm:min-h-10"
    :disabled="sending"
    :aria-busy="sending"
    @click="ask"
  >
    <FlowIcon class="size-4" />
    {{ __('Ask Flow') }}
  </button>
</template>

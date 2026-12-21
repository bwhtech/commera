<script setup>
import { ref } from 'vue'
import { Button, Popover, Textarea } from 'frappe-ui'
import FlowIcon from './FlowIcon.vue'
import { trySubmit, useMethodAction } from '../data/api'
import { canUseFlow } from '../data/boot'
import { settings } from '../ia/settings'
import { __ } from '../data/translation'

const props = defineProps({
  prompt: { type: String, required: true },
})

const message = ref(props.prompt)
const sending = ref(false)
const sessionAction = useMethodAction('frappe.flow.api.api.create_session')
const runAction = useMethodAction('frappe.flow.api.api.run')

// Flow's panel sits under the page's dialogs, so Settings closes before it opens.
function openFlow(session) {
  settings.open = false
  window.flow?.open({ session })
}

async function ask(close) {
  if (sending.value || !message.value.trim()) return
  sending.value = true
  try {
    const started =
      (await trySubmit(sessionAction, {})) &&
      (await trySubmit(runAction, { session: sessionAction.data.name, message: message.value.trim() }))
    close()
    // Refused, as with no AI model yet: Flow opens on its own setup screen.
    openFlow(started ? sessionAction.data.name : undefined)
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <Popover v-if="canUseFlow" align="end" :offset="4" @open="message = prompt">
    <template #trigger>
      <Button :label="__('Ask Flow')">
        <template #prefix><FlowIcon class="size-4" /></template>
      </Button>
    </template>
    <template #default="{ close }">
      <div class="w-80 max-w-[calc(100vw-2rem)] space-y-3 p-3">
        <Textarea v-model="message" :label="__('Ask Flow')" :rows="8" />
        <div class="flex justify-end gap-2">
          <Button :label="__('Cancel')" :disabled="sending" @click="close" />
          <Button :label="__('Ask')" variant="solid" theme="gray" :loading="sending" :disabled="!message.trim()" @click="ask(close)" />
        </div>
      </div>
    </template>
  </Popover>
</template>

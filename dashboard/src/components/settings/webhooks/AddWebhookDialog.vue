<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dialog, FormControl } from 'frappe-ui'
import WebhookEventPicker from './WebhookEventPicker.vue'
import { webhookActions } from '../../../data/webhooks'
import { __ } from '../../../data/translation'

const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['created'])

const url = ref('')
const events = ref([])
const saving = ref(false)
const touchedUrl = ref(false)

const urlError = computed(() => {
  const trimmed = url.value.trim()
  if (!trimmed) return touchedUrl.value ? __('Enter an endpoint URL.') : ''
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol !== 'https:') return __('Endpoint URL must start with https://.')
    return ''
  } catch {
    return __('Enter a valid URL starting with https://.')
  }
})

const blockReason = computed(() => {
  if (!url.value.trim()) return __('Enter an endpoint URL.')
  if (urlError.value) return urlError.value
  if (!events.value.length) return __('Pick at least one event.')
  return ''
})

const canSave = computed(() => !blockReason.value)

watch(open, (isOpen) => {
  if (!isOpen) return
  url.value = ''
  events.value = []
  touchedUrl.value = false
})

async function save() {
  touchedUrl.value = true
  if (!canSave.value) return
  saving.value = true
  const created = await webhookActions.call('create_webhook', { url: url.value.trim(), events: events.value })
  saving.value = false
  if (!created) return
  open.value = false
  emit('created', created)
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Add webhook')" size="2xl">
    <template #default>
      <div class="space-y-4">
        <FormControl
          v-model="url"
          type="url"
          :label="__('Endpoint URL')"
          :description="__('Commera posts each event here as JSON.')"
          :error="urlError"
          placeholder="https://shop.example.com/api/webhooks/commera"
          required
          @blur="touchedUrl = true"
        />
        <div>
          <span class="text-sm text-ink-gray-6">{{ __('Events') }}</span>
          <div class="mt-2 max-h-80 overflow-y-auto pe-1">
            <WebhookEventPicker v-model="events" />
          </div>
        </div>
      </div>
    </template>
    <template #actions>
      <div class="flex flex-wrap items-center justify-end gap-2">
        <p v-if="blockReason" class="me-auto text-xs text-ink-gray-5">{{ blockReason }}</p>
        <Button :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          :label="__('Add webhook')"
          :disabled="!canSave"
          :loading="saving"
          @click="save"
        />
      </div>
    </template>
  </Dialog>
</template>

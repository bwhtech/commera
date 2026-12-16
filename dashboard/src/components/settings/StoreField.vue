<script setup>
import { Button, TextInput } from 'frappe-ui'
import { __ } from '../../data/translation'

defineProps({
  field: { type: String, required: true },
  label: { type: String, required: true },
  value: { type: String, default: '' },
  feedback: { type: Object, default: null },
})
defineEmits(['edit', 'commit', 'revert'])
</script>

<template>
  <div class="w-full sm:w-72">
    <TextInput
      :model-value="value"
      :aria-label="label"
      :aria-invalid="!!feedback?.error"
      :aria-describedby="'hint-' + field"
      :type="field === 'contact_email' ? 'email' : 'text'"
      @update:model-value="$emit('edit', $event)"
      @change="$emit('commit', $event)"
    />
    <div :id="'hint-' + field" role="status" class="text-sm text-ink-gray-6">
      <div v-if="feedback?.error" class="mt-1 flex items-center gap-2 text-ink-red-4">
        {{ feedback.error }}
        <Button :label="__('Revert')" @click="$emit('revert')" />
      </div>
      <span v-else>{{ feedback?.status }}</span>
    </div>
  </div>
</template>

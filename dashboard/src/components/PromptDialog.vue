<script setup>
/** Single-field prompt invoked via `askValue` in utils/confirmDialog.js; delegates sheet/guard behavior to FormDialog. */
import { computed } from 'vue'
import { FormControl } from 'frappe-ui'
import FormDialog from './FormDialog.vue'
import { isPromptDirty, promptState, submitPrompt } from '../utils/confirmDialog'
import { __ } from '../data/translation'

const isEmpty = computed(() => String(promptState.value ?? '').trim() === '')
const isDirty = computed(isPromptDirty)
</script>

<template>
  <FormDialog
    :return-focus="promptState.returnFocus"
    v-model:open="promptState.open"
    size="md"
    :title="promptState.title"
    :description="promptState.message"
    :primary-label="promptState.confirmLabel"
    :primary-disabled="isEmpty"
    :reason="isEmpty ? (promptState.type === 'select' ? __('Choose an option.') : __('Enter a value.')) : ''"
    :loading="promptState.loading"
    :dirty="isDirty"
    @submit="submitPrompt"
  >
    <FormControl
      v-model="promptState.value"
      :type="promptState.type"
      :options="promptState.type === 'select' ? promptState.options : undefined"
      :label="promptState.label"
      :inputmode="promptState.type === 'number' ? 'numeric' : undefined"
      required
      @keydown.enter.prevent="isEmpty || submitPrompt()"
    />
  </FormDialog>
</template>

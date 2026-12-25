<script setup>
import { nextTick, useTemplateRef } from 'vue'
import { Alert, Button } from 'frappe-ui'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { focusIfLost } from '../../../utils/focus'

const props = defineProps({
  // A read that failed.
  request: { type: Object, required: true },
  // From useSettledError, so the notice stays through a retry.
  error: { type: Object, required: true },
  title: { type: String, required: true },
})

const button = useTemplateRef('button')

// The notice goes once the read works, and its focus with it, so focus moves to what replaced it.
async function retry() {
  if (props.request.loading) return
  const section = button.value.$el.closest('section')
  await props.request.reload()
  await nextTick()
  if (!button.value) focusIfLost(section, section.querySelector('h3[tabindex], button'))
}
</script>

<template>
  <Alert class="mt-3 text-balance !bg-surface-gray-2" theme="red" :title="title" :description="errorMessage(error)">
    <template #actions>
      <!-- Not :loading, which disables the button and drops its focus. -->
      <Button
        ref="button"
        variant="outline"
        theme="gray"
        :label="request.loading ? __('Trying again…') : __('Try again')"
        :aria-disabled="request.loading"
        @click="retry"
      />
    </template>
  </Alert>
</template>

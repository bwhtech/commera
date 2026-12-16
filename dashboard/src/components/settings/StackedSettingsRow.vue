<script setup>
import { onMounted, onUpdated, ref, useId } from 'vue'

defineProps({
  title: { type: String, required: true },
  description: { type: String, default: undefined },
  required: { type: Boolean, default: false },
})

// Same lookup as frappe-ui's SettingsRow: the controls generate their own ids, so the label finds it.
const CONTROL_SELECTOR = '[data-slot="control"], [role="combobox"], input, select, textarea'

const control = ref(null)
const controlId = ref(undefined)
const descriptionRef = ref(null)
const descriptionId = useId()

function syncControlId() {
  const el = control.value?.querySelector(CONTROL_SELECTOR)
  controlId.value = el?.id || undefined
  if (!el) return
  if (descriptionRef.value) el.setAttribute('aria-describedby', descriptionId)
  else if (el.getAttribute('aria-describedby') === descriptionId) el.removeAttribute('aria-describedby')
}

onMounted(syncControlId)
onUpdated(syncControlId)
</script>

<template>
  <div class="py-3.5">
    <component
      :is="controlId ? 'label' : 'div'"
      :for="controlId"
      class="block text-base-medium leading-tighter text-ink-gray-8"
      :class="{ 'cursor-pointer': controlId }"
    >
      {{ title }}<span v-if="required" class="ms-0.5 text-ink-red-5" aria-hidden="true">*</span>
    </component>
    <div
      v-if="description || $slots.description"
      :id="descriptionId"
      ref="descriptionRef"
      class="mt-1 text-base leading-5 text-ink-gray-6"
    >
      <slot name="description">{{ description }}</slot>
    </div>
    <div ref="control" class="mt-2.5">
      <slot />
    </div>
  </div>
</template>

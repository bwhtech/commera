<script setup>
import { ref, watch } from 'vue'
import { watchDebounced } from '@vueuse/core'
import { TextInput } from 'frappe-ui'

/** Hands the list its query once typing pauses, so each keystroke does not start and abort a read. */
const query = defineModel({ type: String, default: '' })
const text = ref(query.value)

watch(query, (value) => (text.value = value))
watchDebounced(text, (value) => (query.value = value), { debounce: 250 })
</script>

<template>
  <TextInput v-model="text">
    <template #prefix>
      <span class="lucide-search size-4" aria-hidden="true" />
    </template>
  </TextInput>
</template>

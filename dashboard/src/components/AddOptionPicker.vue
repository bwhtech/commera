<script setup>
import { watch } from 'vue'
import { Button, Combobox } from 'frappe-ui'
import { storeExamples } from '../data/categoryExamples'

defineProps({
  options: { type: Array, required: true },
  loading: { type: Boolean, default: false },
  variant: { type: String, default: 'subtle' },
  label: { type: String, default: '' },
  icon: { type: String, default: 'lucide-plus' },
  size: { type: String, default: 'sm' },
})

const open = defineModel('open', { type: Boolean, default: false })
const query = defineModel('query', { type: String, default: '' })
watch(open, (isOpen) => isOpen && (query.value = ''))
const emit = defineEmits(['pick'])
</script>

<template>
  <Combobox
    v-model:open="open"
    v-model:query="query"
    :model-value="null"
    :options="options"
    :placeholder="__('Search, or type a new one like {0}', [storeExamples.optionName])"
    :loading="loading"
    @update:model-value="(name) => name && emit('pick', name)"
  >
    <template #trigger>
      <Button :variant="variant" :size="size" :icon-left="icon" :label="label || __('Add option', null, 'Product option')" />
    </template>
    <template #item-use="{ query }">{{ __('Use “{0}”', [query.trim()]) }}</template>
    <template #item-create="{ query }">{{ __('Create option “{0}”', [query.trim()]) }}</template>
  </Combobox>
</template>

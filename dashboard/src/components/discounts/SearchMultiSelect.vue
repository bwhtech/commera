<script setup>
import { computed } from 'vue'
import { MultiSelect } from 'frappe-ui'
import ChosenList from './ChosenList.vue'
import { useTargetSearch } from '../../data/discounts'
import { __ } from '../../data/translation'

const selected = defineModel({ type: Array, required: true })
const props = defineProps({
  targetType: { type: String, required: true },
  label: { type: String, required: true },
  placeholder: { type: String, default: () => __('Search') },
  error: { type: String, default: undefined },
  knownLabels: { type: Object, default: () => ({}) },
})

const { query, results, labels, optionsWith } = useTargetSearch(() => props.targetType)
Object.assign(labels.value, props.knownLabels)

const options = computed(() => optionsWith(selected.value))
const chosen = computed(() => selected.value.map((value) => ({ value, label: labels.value[value] ?? value })))

function choose(values) {
  selected.value = values
}

defineExpose({ labels })
</script>

<template>
  <div class="min-w-0 space-y-2">
    <MultiSelect
      :model-value="selected"
      v-model:query="query"
      :options="options"
      :filterable="false"
      :loading="results.loading"
      :label="label"
      :placeholder="placeholder"
      :error="error"
      @update:model-value="choose"
      @update:open="(open) => !open && (query = '')"
    >
      <!-- The chosen ones are listed below, so the field keeps offering the next one. -->
      <template #summary><span class="text-ink-gray-5">{{ placeholder }}</span></template>
    </MultiSelect>
    <ChosenList :items="chosen" @remove="(value) => choose(selected.filter((item) => item !== value))" />
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { __ } from '../../data/translation'
import SearchMultiSelect from './SearchMultiSelect.vue'

// Owns rows of one role and type; leaves every other row alone.
const targets = defineModel({ type: Array, required: true })
const props = defineProps({
  role: { type: String, required: true },
  targetType: { type: String, required: true },
  label: { type: String, required: true },
  placeholder: { type: String, default: () => __('Search') },
  error: { type: String, default: undefined },
})

const picker = ref(null)
const ownsRow = (row) => row.role === props.role && row.target_type === props.targetType
const ownRows = computed(() => targets.value.filter(ownsRow))
const knownLabels = computed(() => Object.fromEntries(ownRows.value.filter((row) => row.title).map((row) => [row.target, row.title])))

const selected = computed({
  get: () => ownRows.value.map((row) => row.target),
  set: (values) => {
    const kept = new Map(ownRows.value.map((row) => [row.target, row]))
    const toRow = (target) =>
      kept.get(target) ?? { role: props.role, target_type: props.targetType, target, title: picker.value?.labels[target] }
    targets.value = [...targets.value.filter((row) => !ownsRow(row)), ...values.map(toRow)]
  },
})
</script>

<template>
  <SearchMultiSelect
    ref="picker"
    v-model="selected"
    :target-type="targetType"
    :label="label"
    :placeholder="placeholder"
    :known-labels="knownLabels"
    :error="error"
  />
</template>

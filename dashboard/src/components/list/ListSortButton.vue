<script setup>
/** The list's sort as one labelled button at every width: it names the current order and lists every server sort. */
import { computed } from 'vue'
import { Dropdown } from 'frappe-ui'
import ResponsiveButton from '../ResponsiveButton.vue'
import { __ } from '../../data/translation'

const props = defineProps({
  // [{ key, direction, label }], the first being the list's default.
  choices: { type: Array, required: true },
})
const sort = defineModel({ type: Object, required: true })

const isCurrent = (choice) => choice.key === sort.value.key && choice.direction === sort.value.direction
const current = computed(() => props.choices.find(isCurrent))
const options = computed(() =>
  props.choices.map((choice) => ({
    label: choice.label,
    icon: isCurrent(choice) ? 'lucide-check' : null,
    onClick: () => (sort.value = { key: choice.key, direction: choice.direction }),
  })),
)
</script>

<template>
  <Dropdown :options="options" align="end">
    <ResponsiveButton class="touch-target" icon="lucide-arrow-down-up" :label="current?.label ?? __('Sort')" :tooltip="__('Sort')" />
  </Dropdown>
</template>

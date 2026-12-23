<script setup>
import { computed } from 'vue'
import { Button, Dropdown } from 'frappe-ui'
import { __ } from '../data/translation'

const range = defineModel({ type: String, required: true })

const RANGES = [
  { value: 'Last 7 days', label: __('Last 7 days') },
  { value: 'Last 30 days', label: __('Last 30 days') },
  { value: 'Last 12 months', label: __('Last 12 months') },
  { value: 'Last 36 months', label: __('Last 36 months') },
]

const label = computed(() => RANGES.find((option) => option.value === range.value)?.label ?? range.value)
const options = RANGES.map(({ value, label }) => ({ label, onClick: () => (range.value = value) }))
</script>

<template>
  <Dropdown :options="options" align="end">
    <Button :label="label" icon-right="lucide-chevron-down" />
  </Dropdown>
</template>

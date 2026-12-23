<script setup>
// The built-in reports share this header. A report answers a question, so it has no primary action.
import { computed } from 'vue'
import { Button, Dropdown } from 'frappe-ui'
import { __ } from '../data/translation'
import AppPageHeader from './AppPageHeader.vue'
import ResponsiveButton from './ResponsiveButton.vue'

const props = defineProps({
  title: { type: String, required: true },
  range: { type: String, required: true },
  canCompare: { type: Boolean, default: true },
  compare: { type: Boolean, default: false },
})

const emit = defineEmits(['update:range', 'update:compare'])

const RANGES = [
  { value: 'Last 7 days', label: __('Last 7 days') },
  { value: 'Last 30 days', label: __('Last 30 days') },
  { value: 'Last 12 months', label: __('Last 12 months') },
  { value: 'Last 36 months', label: __('Last 36 months') },
]

const rangeLabel = computed(() => RANGES.find((option) => option.value === props.range)?.label ?? props.range)
</script>

<template>
  <!-- No `back-to`: the header does not know where the reader came from. The breadcrumb is the way up. -->
  <AppPageHeader
    :title="title"
    :breadcrumbs="[{ label: __('Analytics'), route: '/analytics' }, { label: title }]"
  >
    <template #actions>
      <Dropdown :options="RANGES.map(({ value, label }) => ({ label, onClick: () => emit('update:range', value) }))">
        <Button :label="rangeLabel" icon-right="lucide-chevron-down" />
      </Dropdown>
      <!-- Compare drops to its icon on a phone, so the title keeps its room. -->
      <ResponsiveButton
        v-if="canCompare"
        :label="__('Compare')"
        icon="lucide-git-compare"
        :variant="compare ? 'subtle' : 'ghost'"
        @click="emit('update:compare', !compare)"
      />
    </template>
  </AppPageHeader>
</template>


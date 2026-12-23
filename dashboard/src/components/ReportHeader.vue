<script setup>
// The built-in reports share this header. A report answers a question, so it has no primary action.
import { __ } from '../data/translation'
import AppPageHeader from './AppPageHeader.vue'
import ReportRangePicker from './ReportRangePicker.vue'
import ResponsiveButton from './ResponsiveButton.vue'

defineProps({
  title: { type: String, required: true },
  range: { type: String, required: true },
  canCompare: { type: Boolean, default: true },
  compare: { type: Boolean, default: false },
})

const emit = defineEmits(['update:range', 'update:compare'])
</script>

<template>
  <!-- No `back-to`: the header does not know where the reader came from. The breadcrumb is the way up. -->
  <AppPageHeader
    :title="title"
    :breadcrumbs="[{ label: __('Analytics'), route: '/analytics' }, { label: title }]"
  >
    <template #actions>
      <ReportRangePicker :model-value="range" @update:model-value="emit('update:range', $event)" />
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


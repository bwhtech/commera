<script setup>
// Two Buttons, one rendered at a time: frappe-ui's Button cannot switch between a label and an icon alone.
import { usePageQuery } from '../utils/pageWidth'
import { Button } from 'frappe-ui'

defineOptions({ inheritAttrs: false })

defineProps({
  label: { type: String, required: true },
  icon: { type: String, required: true },
  // Icon only on a wide page too, for a header narrowed by the pane beside it.
  compact: { type: Boolean, default: false },
  iconPosition: {
    type: String,
    default: 'left',
    validator: (value) => ['left', 'right'].includes(value),
  },
})

const isWide = usePageQuery('(min-width: 640px)')
</script>

<template>
  <Button
    v-if="isWide && !compact"
    :label="label"
    :icon-left="iconPosition === 'left' ? icon : undefined"
    :icon-right="iconPosition === 'right' ? icon : undefined"
    v-bind="$attrs"
  />
  <Button v-else :label="label" :icon="icon" :tooltip="isWide ? label : undefined" v-bind="$attrs" />
</template>

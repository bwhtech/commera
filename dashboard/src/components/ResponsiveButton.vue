<script setup>
/**
 * A labelled action on a desktop header, its icon alone on a phone.
 *
 * frappe-ui's Button cannot do this in one element: `isIconButton` keys off the
 * icon props and swaps the whole size scale, so the phone gets its own Button.
 * Only one of them is rendered at a time, so a wrapping Dropdown or Tooltip
 * always anchors to the visible one. Everything else — @click, :disabled,
 * variant, theme, route — reaches it through $attrs.
 *
 * `label` goes to the icon-only copy too because frappe-ui maps it to aria-label.
 */
import { usePageQuery } from '../utils/pageWidth'
import { Button } from 'frappe-ui'

defineOptions({ inheritAttrs: false })

defineProps({
  label: { type: String, required: true },
  icon: { type: String, required: true },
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
    v-if="isWide"
    :label="label"
    :icon-left="iconPosition === 'left' ? icon : undefined"
    :icon-right="iconPosition === 'right' ? icon : undefined"
    v-bind="$attrs"
  />
  <Button v-else :label="label" :icon="icon" v-bind="$attrs" />
</template>

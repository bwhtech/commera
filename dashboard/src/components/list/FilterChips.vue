<script setup>
/** The list's applied filters as chips under the toolbar, each removable, so the narrowing is visible without opening Filter. */
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import { appliedConditions, describeCondition } from '../../utils/filterChips'
import { shortDate } from '../../data/format'
import { money } from '../../data/formatter'
import { __ } from '../../data/translation'

const props = defineProps({
  fields: { type: Array, required: true },
  // Off while the list's empty state shows, so its one clear button is the only one.
  clearable: { type: Boolean, default: true },
})
const conditions = defineModel({ type: Array, required: true })

const chips = computed(() =>
  appliedConditions(conditions.value).map(({ condition, index }) => ({ index, text: describeCondition(condition, props.fields, { date: shortDate, money }) })),
)

const remove = (index) => (conditions.value = conditions.value.filter((_, position) => position !== index))
</script>

<template>
  <ul v-if="chips.length" class="mt-3 flex flex-wrap items-center gap-2" :aria-label="__('Applied filters')">
    <li
      v-for="chip in chips"
      :key="chip.index"
      class="inline-flex h-7 max-w-full items-center gap-0.5 rounded-full bg-surface-gray-2 pe-0.5 ps-3 text-sm text-ink-gray-7"
    >
      <span class="truncate">{{ chip.text }}</span>
      <Button
        icon="lucide-x"
        variant="ghost"
        size="sm"
        class="shrink-0 rounded-full"
        :label="__('Remove filter: {0}', [chip.text])"
        @click="remove(chip.index)"
      />
    </li>
    <li v-if="clearable && chips.length > 1">
      <Button variant="ghost" size="sm" :label="__('Clear all')" @click="conditions = []" />
    </li>
  </ul>
</template>

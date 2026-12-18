<script setup>
import { moneyIn } from '../../data/formatter'
import { computed, ref } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { Button, Checkbox } from 'frappe-ui'
import Thumb from '../Thumb.vue'
import { discountMoney } from '../../data/format'
import { __ } from '../../data/translation'

/**
 * One order line in Unfulfilled or a Package card. Tapping a clamped title expands it inline
 * with the SKU; tapping an unclamped title ticks the row when selectable.
 */
const props = defineProps({
  currency: { type: String, default: undefined },
  item: { type: Object, required: true },
  qty: { type: Number, required: true },
  selectable: { type: Boolean, default: false },
  indent: { type: Boolean, default: false },
  picked: { type: Number, default: 0 },
  showDiscounts: { type: Boolean, default: false },
})
const money = (amount) => moneyIn(amount, props.currency)
const emit = defineEmits(['toggle', 'step'])

const expanded = ref(false)
const titleEl = ref(null)
const clamped = ref(false)
useResizeObserver(titleEl, () => {
  const element = titleEl.value?.$el || titleEl.value
  if (element && !expanded.value) clamped.value = element.scrollHeight > element.clientHeight + 1
})

const lineTotal = computed(() => {
  const orderedQty = Number(props.item.qty) || 0
  if (orderedQty > 0 && props.item.amount != null) {
    return (Number(props.item.amount) * props.qty) / orderedQty
  }
  return (Number(props.item.rate) || 0) * props.qty
})

const variantParts = computed(() => {
  const parts = [props.item.option, props.item.size].filter(Boolean)
  if (expanded.value && props.item.item_code) parts.push(props.item.item_code)
  return parts.join(' · ')
})

const tooltipText = computed(() =>
  props.item.item_code ? `${props.item.title}\n${props.item.item_code}` : props.item.title,
)
</script>

<template>
  <li
    class="flex items-center gap-3 py-2.5 pe-4 transition-colors"
    :class="[
      selectable ? 'cursor-pointer ps-3 hover:bg-surface-gray-1' : indent ? 'ps-4 sm:ps-[2.375rem]' : 'ps-4',
      picked ? 'bg-surface-gray-2 hover:bg-surface-gray-2' : '',
    ]"
    @click="selectable && emit('toggle')"
  >
    <div v-if="selectable" class="flex shrink-0 items-center" @click.stop>
      <Checkbox
        :model-value="picked > 0"
        :aria-label="__('Select {0}', [[item.title, variantParts].filter(Boolean).join(' · ')])"
        @update:model-value="emit('toggle')"
      />
    </div>
    <Thumb :image="item.image" size="size-10" />
    <div class="min-w-0 flex-1">
      <button
        v-if="clamped || expanded"
        type="button"
        class="w-full cursor-default text-pretty rounded text-start text-base text-ink-gray-9 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
        :class="{ 'line-clamp-2': !expanded }"
        :aria-expanded="expanded"
        :title="expanded ? undefined : tooltipText"
        @click.stop="expanded = !expanded"
      >
        {{ item.title }}
      </button>
      <p
        v-else
        ref="titleEl"
        class="line-clamp-2 text-pretty text-base text-ink-gray-9"
        :title="tooltipText"
      >
        {{ item.title }}
      </p>
      <p v-if="variantParts" class="mt-0.5 truncate text-sm text-ink-gray-6">{{ variantParts }}</p>
      <p
        v-for="(discount, index) in showDiscounts ? item.discounts : []"
        :key="`${index}-${discount.label}`"
        class="mt-0.5 flex items-center gap-1 truncate text-sm text-ink-gray-6"
      >
        <span class="lucide-tag size-3 shrink-0" aria-hidden="true" />
        {{ discount.label }} · {{ discountMoney(discount.amount, money) }}
      </p>
    </div>

    <div v-if="selectable && qty > 1" class="flex shrink-0 items-center gap-1" @click.stop>
      <Button
        variant="outline"
        size="sm"
        icon="lucide-minus"
        :label="__('One fewer')"
        :disabled="picked <= 0"
        @click="emit('step', -1)"
      />
      <span
        class="w-12 text-center text-sm tabular-nums"
        :class="picked > 0 ? 'font-medium text-ink-gray-9' : 'text-ink-gray-5'"
      >
        {{ __('{0} of {1}', [picked, qty]) }}
      </span>
      <Button
        variant="outline"
        size="sm"
        icon="lucide-plus"
        :label="__('One more')"
        :disabled="picked >= qty - 1e-9"
        @click="emit('step', 1)"
      />
    </div>

    <div class="flex shrink-0 flex-col items-end gap-1 sm:flex-row sm:items-center sm:gap-3">
      <span
        v-if="!(selectable && qty > 1)"
        class="rounded-4 py-0.5 text-sm font-medium tabular-nums"
        :class="
          qty > 1
            ? 'bg-surface-gray-3 px-1.5 text-ink-gray-9 max-sm:-me-1.5'
            : 'px-0 text-ink-gray-8 sm:px-1.5'
        "
        :aria-label="__('Quantity {0}', [qty])"
      >
        × {{ qty }}
      </span>
      <span class="text-end text-sm tabular-nums text-ink-gray-6 sm:w-20 sm:text-base sm:text-ink-gray-8">
        {{ money(lineTotal) }}
      </span>
    </div>
  </li>
</template>

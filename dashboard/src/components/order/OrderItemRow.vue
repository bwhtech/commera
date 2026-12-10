<script setup>
import Thumb from '../Thumb.vue'
import { discountMoney, money } from '../../data/format'
import { __ } from '../../data/translation'

/** One order line: what it is, its price × quantity and its amount, and how much of it went out. */
const props = defineProps({
  item: { type: Object, required: true },
  showShipped: { type: Boolean, default: false },
})

const orderedQty = () => props.item.ordered_qty ?? props.item.qty
const isPartShipped = () => props.item.delivered_qty > 0 && props.item.delivered_qty < orderedQty()
</script>

<template>
  <div class="flex items-center gap-3 px-4 py-3">
    <Thumb :image="item.image" size="size-10" />
    <div class="min-w-0 flex-1">
      <p class="line-clamp-2 text-base text-ink-gray-8" :title="item.item_name ?? item.title">{{ item.title }}</p>
      <p class="mt-1 truncate text-sm text-ink-gray-6">
        <span v-if="item.option">{{ item.option }} · </span><span v-if="item.size">{{ item.size }} · </span>{{ item.item_code }}
      </p>
      <p class="mt-1 text-sm text-ink-gray-6 tabular-nums sm:max-lg:hidden xl:hidden">{{ money(item.rate) }} × {{ item.qty }}</p>
      <p v-if="showShipped && isPartShipped()" class="mt-1 text-sm text-ink-gray-7 tabular-nums">
        {{ __('{0} of {1} shipped', [item.delivered_qty, orderedQty()]) }}
      </p>
      <p
        v-for="(discount, index) in item.discounts"
        :key="`${index}-${discount.label}`"
        class="mt-1 flex items-center gap-1 truncate text-sm text-ink-gray-6"
      >
        <span class="lucide-tag size-3.5 shrink-0" aria-hidden="true" />
        {{ discount.label }} · {{ discountMoney(discount.amount) }}
      </p>
    </div>
    <span class="w-28 shrink-0 text-end text-base text-ink-gray-6 tabular-nums max-sm:hidden lg:max-xl:hidden">
      {{ money(item.rate) }} × {{ item.qty }}
    </span>
    <span class="shrink-0 text-end text-base text-ink-gray-8 tabular-nums sm:w-24">{{ money(item.amount) }}</span>
  </div>
</template>

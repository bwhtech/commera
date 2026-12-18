<script setup>
import { computed } from 'vue'
import EmptyState from '../EmptyState.vue'
import OrderItemRow from './OrderItemRow.vue'
import { groupItems } from './orderView'
import { __ } from '../../data/translation'

/**
 * The order's lines. On a part-shipped order they split into what is still to ship and what has
 * gone out, so whoever packs the rest sees exactly what goes in the box.
 */
const props = defineProps({ items: { type: Array, required: true } })

const groups = computed(() => groupItems(props.items))

const unitsLabel = (units) => (units === 1 ? __('1 unit') : __('{0} units', [units]))
</script>

<template>
  <div v-if="groups.split" class="border-t border-outline-gray-1">
    <h3 class="flex items-baseline gap-2 bg-surface-gray-1 px-4 py-2 text-sm text-ink-gray-7">
      <span class="lucide-package size-3.5 self-center text-ink-amber-7" aria-hidden="true" />
      {{ __('To ship') }}
      <span class="text-ink-gray-6 tabular-nums">{{ unitsLabel(groups.toShipUnits) }}</span>
    </h3>
    <div class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
      <OrderItemRow v-for="(item, index) in groups.toShip" :key="`${index}-${item.item_code}`" :item="item" show-shipped />
    </div>
    <h3 class="flex items-baseline gap-2 border-t border-outline-gray-1 bg-surface-gray-1 px-4 py-2 text-sm text-ink-gray-7">
      <span class="lucide-check size-3.5 self-center text-ink-green-7" aria-hidden="true" />
      {{ __('Shipped') }}
      <span class="text-ink-gray-6 tabular-nums">{{ unitsLabel(groups.shippedUnits) }}</span>
    </h3>
    <div class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
      <OrderItemRow v-for="(item, index) in groups.shipped" :key="`${index}-${item.item_code}`" :item="item" />
    </div>
  </div>

  <div v-else class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
    <OrderItemRow v-for="(item, index) in items" :key="`${index}-${item.item_code}`" :item="item" />
  </div>

  <EmptyState v-if="!items.length" compact icon="lucide-package" :title="__('No items on this order')" />
</template>

<script setup>
import { computed } from 'vue'
import ProductNeedsStock from './ProductNeedsStock.vue'
import { orderWord } from './productDetail'
import { money, priceRange } from '../../data/format'
import { __ } from '../../data/translation'

const props = defineProps({
  product: { type: Object, required: true },
  stats: { type: Object, required: true },
  // Stock warnings are for what shoppers can reach; a draft that never went live has nothing to warn about.
  isLive: { type: Boolean, required: true },
  // A product sold as one item edits its price and stock in the form, so they are not repeated here.
  isSingleItem: { type: Boolean, default: false },
})
defineEmits(['open-stock'])

const tracksStock = computed(() => props.product.tracks_stock !== false)
const priceLabel = computed(() => priceRange(props.stats.priceLow, props.stats.priceHigh))
const hasSales = computed(() => props.stats.unitsSold > 0 || props.stats.orderCount > 0)
</script>

<!-- The standing answer to "how is this product doing". Nothing here is an
     editor: everything editable lives in the form to the left, and repeating
     it here would only raise the question of which copy is real. -->
<template>
  <div class="divide-y divide-outline-gray-1">
    <section v-if="!isSingleItem || (tracksStock && stats.committed)" class="px-4 py-4">
      <h3 class="text-sm text-ink-gray-6">{{ __('At a glance') }}</h3>
      <dl class="mt-3 space-y-2">
        <div v-if="!isSingleItem" class="flex items-baseline justify-between gap-3">
          <dt class="text-base text-ink-gray-6">{{ __('Price') }}</dt>
          <dd class="text-base text-ink-gray-8 tabular-nums">{{ priceLabel }}</dd>
        </div>
        <div v-if="!isSingleItem && tracksStock" class="flex items-baseline justify-between gap-3">
          <dt class="text-base text-ink-gray-6">{{ __('In stock') }}</dt>
          <dd class="text-base text-ink-gray-8 tabular-nums">{{ stats.onHand }}</dd>
        </div>
        <div v-if="tracksStock && stats.committed" class="flex items-baseline justify-between gap-3">
          <dt class="text-base text-ink-gray-6">{{ __('Units to ship') }}</dt>
          <dd class="text-base text-ink-gray-8 tabular-nums">{{ stats.committed }}</dd>
        </div>
      </dl>
    </section>

    <section class="px-4 py-4">
      <h3 class="text-sm text-ink-gray-6">{{ __('Last 30 days') }}</h3>
      <div v-if="hasSales" class="mt-3 grid grid-cols-3 gap-3">
        <div>
          <p class="text-lg text-ink-gray-9 tabular-nums">{{ stats.unitsSold }}</p>
          <p class="mt-0.5 text-sm text-ink-gray-6">{{ __('sold') }}</p>
        </div>
        <div>
          <p class="text-lg text-ink-gray-9 tabular-nums">{{ stats.orderCount }}</p>
          <p class="mt-0.5 text-sm text-ink-gray-6">{{ orderWord(stats.orderCount) }}</p>
        </div>
        <div>
          <p class="text-lg text-ink-gray-9 tabular-nums">{{ money(stats.revenue) }}</p>
          <p class="mt-0.5 text-sm text-ink-gray-6">{{ __('revenue') }}</p>
        </div>
      </div>
      <p v-else class="mt-2 text-p-sm text-ink-gray-6">{{ __('No sales in the last 30 days.') }}</p>
    </section>

    <ProductNeedsStock v-if="isLive && tracksStock" class="px-4 py-4" :product="product" @open="$emit('open-stock', $event)" />
  </div>
</template>

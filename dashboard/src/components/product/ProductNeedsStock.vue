<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button } from 'frappe-ui'
import Thumb from '../Thumb.vue'
import { lowStockLabel, lowStockRows } from './productDetail'
import { __ } from '../../data/translation'

/** The variants that are out or running low; each one opens where its stock is added. */
const props = defineProps({
  product: { type: Object, required: true },
  // A product sold as one item edits its stock in the form's Price and stock card.
  isSingleItem: { type: Boolean, default: false },
})

const SHOWN = 4

const route = useRoute()
const router = useRouter()

const rows = computed(() => lowStockRows(props.product))
const hasNoStock = computed(() =>
  props.product.variants.every((variant) => variant.sizes.every((size) => (size.stock ?? 0) <= 0)),
)
const showsAll = ref(false)
const shownRows = computed(() => (showsAll.value ? rows.value : rows.value.slice(0, SHOWN)))

function scrollToStock() {
  const sectionId = props.isSingleItem ? 'product-pricing' : 'product-variants'
  document.getElementById(sectionId)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// The variant editor opens the color named in `?variant=`, with its sizes and Add stock.
function openRow(row) {
  if (props.isSingleItem) scrollToStock()
  else router.replace({ query: { ...route.query, variant: row.variant } })
}
</script>

<template>
  <section v-if="rows.length">
    <h3 class="text-sm text-ink-gray-6">{{ __('Needs stock') }}</h3>
    <div v-if="hasNoStock" class="mt-2 flex items-center justify-between gap-3">
      <p class="text-p-sm text-ink-gray-6">{{ __('No stock yet') }}</p>
      <Button :label="__('Add stock')" variant="ghost" @click="scrollToStock" />
    </div>
    <template v-else>
      <ul class="-mx-2 mt-2">
        <li v-for="row in shownRows" :key="row.id">
          <button
            type="button"
            class="flex w-full items-center gap-2.5 rounded-4 px-2 py-1.5 text-start hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
            :aria-label="__('Add stock to {0}', [row.title])"
            @click="openRow(row)"
          >
            <Thumb :image="row.image" size="size-6" />
            <span class="min-w-0 flex-1 truncate text-base text-ink-gray-8">{{ row.title }}</span>
            <span class="shrink-0 text-sm tabular-nums" :class="lowStockLabel(row.stock).tone">
              {{ lowStockLabel(row.stock).text }}
            </span>
          </button>
        </li>
      </ul>
      <Button
        v-if="rows.length > SHOWN"
        class="-ms-2 mt-1"
        variant="ghost"
        :label="showsAll ? __('Show fewer') : __('Show {0} more', [rows.length - SHOWN])"
        @click="showsAll = !showsAll"
      />
    </template>
  </section>
</template>

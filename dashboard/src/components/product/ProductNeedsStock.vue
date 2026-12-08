<script setup>
import { computed, ref } from 'vue'
import { Button } from 'frappe-ui'
import Thumb from '../Thumb.vue'
import { hasNoStock, lowStockRows } from './productDetail'
import { lowStockLabel } from './stock'
import { __ } from '../../data/translation'

/** The variants that are out or running low; each one opens where its stock is added. */
const props = defineProps({
  product: { type: Object, required: true },
  // How many rows show before "Show more": fewer on a phone, where the list sits above the form.
  shown: { type: Number, default: 4 },
})

// A row, or null for every size at once when nothing is in stock yet; the page opens the right dialog.
const emit = defineEmits(['open'])

const rows = computed(() => lowStockRows(props.product))
const isEmpty = computed(() => hasNoStock(props.product))
const showsAll = ref(false)
const shownRows = computed(() => (showsAll.value ? rows.value : rows.value.slice(0, props.shown)))
</script>

<template>
  <section v-if="rows.length">
    <h3 class="text-sm text-ink-gray-6">{{ __('Needs stock') }}</h3>
    <div v-if="isEmpty" class="mt-2 flex items-center justify-between gap-3">
      <p class="text-p-sm text-ink-gray-6">{{ __('No stock yet') }}</p>
      <Button :label="__('Add stock')" variant="ghost" @click="emit('open', null)" />
    </div>
    <template v-else>
      <ul class="-mx-2 mt-2">
        <li v-for="row in shownRows" :key="row.id">
          <button
            type="button"
            class="flex w-full items-center gap-2.5 rounded-4 px-2 py-1.5 text-start hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
            :aria-label="__('Add stock to {0}', [row.title])"
            @click="emit('open', row)"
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
        v-if="rows.length > shown"
        class="-ms-2 mt-1"
        variant="ghost"
        size="sm"
        :icon-right="showsAll ? 'lucide-chevron-up' : 'lucide-chevron-down'"
        :aria-expanded="showsAll"
        :label="showsAll ? __('Show fewer') : __('Show {0} more', [rows.length - shown])"
        @click="showsAll = !showsAll"
      />
    </template>
  </section>
</template>

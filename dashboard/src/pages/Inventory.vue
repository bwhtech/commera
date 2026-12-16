<script setup>
import { computed, ref } from 'vue'
import { Button, ScrollArea, Switch, dialog, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import Thumb from '../components/Thumb.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import EmptyState from '../components/EmptyState.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import BulkBar from '../components/BulkBar.vue'
import SearchInput from '../components/SearchInput.vue'
import { useAdminRead, useAdminAction, newRequestKey } from '../data/api'
import { errorMessage } from '../data/errors'
import { stockTone } from '../data/format'
import { __ } from '../data/translation'
import { ia } from '../ia/store'

const lowOnly = ref(false)
const query = ref('')
const selecting = ref(false)
const selection = ref([])

function endSelecting() {
  selecting.value = false
  selection.value = []
}

// commera is single-warehouse (Bin, resolved server-side from Commera Settings) — the mock's
// per-row `locationId` never varied, and there is no pagination control in this frozen layout
// either, so one generous page stands in for it (same call as Attributes.vue/Collections.vue).
const inventoryRequest = useAdminRead('inventory.get_inventory', {
  params: () => ({
    availability: lowOnly.value ? 'low' : undefined,
    search: query.value || undefined,
    page_length: 500,
  }),
  refetch: true,
})

const rows = computed(() => inventoryRequest.data?.rows ?? [])

// "Clear the filters" is a lie on a store with nothing stocked yet, which is the
// state this list is most often first seen in.
const isFiltered = computed(() => lowOnly.value || Boolean(query.value))

function availableStock(item) {
  return item.stock - item.committed
}

const receiveAction = useAdminAction('inventory.receive_stock', { quiet: true })

// commera only exposes receiving stock in (Style Attribute Variant.receive_stock, additive) —
// there is no "set on-hand to X" or reason-coded adjustment endpoint, so "Adjust quantity" here
// can only mean a receipt: a dialog asks for one quantity, applied to every selected line, the
// same one-value-to-many-rows pattern VariantEditor.vue's bulk price editor already uses.
function adjust() {
  const item_codes = [...selection.value]
  if (!item_codes.length) return
  const requestKey = newRequestKey()

  dialog.prompt({
    title: item_codes.length === 1 ? __('Add stock to 1 line') : __('Add stock to {0} lines', [item_codes.length]),
    message: __('Adds this quantity to each selected line. There is no way to set stock to an exact number here.'),
    fields: [{ name: 'value', label: __('Quantity to add'), type: 'number', required: true }],
    onConfirm: async ({ values }) => {
      const qty = Math.max(0, Number(values.value) || 0)
      if (!qty) return

      // A failure stays in the dialog, so a retry resends the same key and cannot book twice.
      try {
        await receiveAction.submit({
          received_quantities: Object.fromEntries(item_codes.map((code) => [code, qty])),
          request_key: requestKey,
        })
      } catch (error) {
        throw new Error(errorMessage(error))
      }

      endSelecting()
      toast.success(__('Adjustment recorded for {0} lines', [item_codes.length]))
      inventoryRequest.reload()
    },
  })
}
</script>

<template>
  <AppPageHeader :title="__('Stock')">
    <template #actions>
      <!-- A real destination, so it stays reachable on a phone rather than dropping out. -->
      <ResponsiveButton :label="__('Adjustments')" icon="lucide-history" route="/inventory/adjustments" />
      <Button
        :label="__('Add stock')"
        icon-left="lucide-plus"
        variant="solid"
        theme="gray"
        @click="selecting = true"
      />
    </template>
  </AppPageHeader>

  <PageBody>
    <div class="flex flex-wrap items-center gap-3">
      <Switch v-model="lowOnly" :label="__('Low stock only')" size="sm" />
      <SearchInput v-model="query" class="min-w-0 flex-1 basis-40 max-sm:order-last max-sm:basis-full sm:ms-auto sm:w-56 sm:flex-none sm:basis-auto" :placeholder="__('Search SKU or product')" />
      <ResponsiveButton
        class="max-sm:ms-auto"
        :label="selecting ? __('Cancel selection') : __('Select')"
        icon="lucide-list-checks"
        :variant="selecting ? 'solid' : 'subtle'"
        theme="gray"
        @click="selecting ? endSelecting() : (selecting = true)"
      />
    </div>

    <BulkBar
      v-if="selecting"
      :count="selection.length"
      :selected-label="selection.length === 1 ? __('1 line selected') : __('{0} lines selected', [selection.length])"
      :empty-label="__('Select lines to act on them')"
      @done="endSelecting"
    >
      <Button :label="__('Adjust quantity')" @click="adjust" />
    </BulkBar>

    <ScrollArea orientation="horizontal" class="mt-3">
      <List
      v-model:selection="selection"
      class="min-w-[56rem]"
      :selectable="selecting"
      :row-height="Math.max(ia.density, 44)"
      :columns="['1fr', '11rem', '6rem', '6rem', '7rem']"
    >
      <ListHeader>
        <ListHeaderCell>{{ __('Product') }}</ListHeaderCell>
        <ListHeaderCell>{{ __('SKU') }}</ListHeaderCell>
        <ListHeaderCell>{{ __('Committed') }}</ListHeaderCell>
        <ListHeaderCell>{{ __('Available') }}</ListHeaderCell>
        <ListHeaderCell>{{ __('On hand') }}</ListHeaderCell>
      </ListHeader>
      <!-- `loading` flips on every param change and the request keeps the previous
           `data`, so guarding on it alone would blank a loaded table on each keystroke
           in the search box. The skeleton means first load only. -->
      <ListSkeleton v-if="inventoryRequest.loading && !rows.length" :columns="5" />
      <ListRows v-else :items="rows" row-key="item_code" v-slot="{ item }">
        <ListRow :value="item.item_code">
          <ListCell>
            <div class="flex min-w-0 items-center gap-2.5">
              <Thumb :image="item.image" size="size-7" />
              <div class="min-w-0">
                <p class="truncate text-base text-ink-gray-8">{{ item.product }}</p>
                <!-- The Available column sits off-screen in the horizontal scroller on a phone,
                     so the number this page exists for rides along on the variant line. It stays
                     on this line rather than a third one because --list-row-height is fixed. -->
                <p class="flex min-w-0 items-center text-sm text-ink-gray-5">
                  <span class="truncate">{{ item.option }} · {{ item.size }}</span>
                  <span
                    class="shrink-0 tabular-nums sm:hidden"
                    :class="stockTone(availableStock(item))"
                  >
                    &nbsp;· {{ __('{0} available', [availableStock(item)]) }}
                  </span>
                </p>
              </div>
            </div>
          </ListCell>
          <ListCell><span class="truncate text-base text-ink-gray-5">{{ item.item_code }}</span></ListCell>
          <ListCell><span class="text-base text-ink-gray-5 tabular-nums">{{ item.committed }}</span></ListCell>
          <ListCell>
            <span class="text-base tabular-nums" :class="stockTone(availableStock(item))">
              {{ availableStock(item) }}
            </span>
          </ListCell>
          <ListCell><span class="text-base text-ink-gray-8 tabular-nums">{{ item.stock }}</span></ListCell>
        </ListRow>
      </ListRows>
    </List>
    </ScrollArea>

    <EmptyState
      v-if="!inventoryRequest.loading && !rows.length"
      icon="lucide-boxes"
      :title="__('No stock yet')"
      :filtered="isFiltered"
      :filtered-title="__('Nothing matches')"
    />
  </PageBody>
</template>


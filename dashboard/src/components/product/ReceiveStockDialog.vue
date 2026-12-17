<script setup>
/**
 * Add stock to any mix of a product's sizes in one pass.
 *
 * Quantities are ADDED, never set: commera's only stock write is
 * `Style Attribute Variant.receive_stock`, a submitted Material Receipt into the
 * ecommerce warehouse. The cost per item is optional per line — left blank, the
 * item's own valuation stands.
 */
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { Button, FormControl, toast } from 'frappe-ui'
import FormDialog from '../FormDialog.vue'
import { useAdminAction, trySubmit, newRequestKey } from '../../data/api'
import { symbolFor } from '../../data/format'
import { stockText, stockTone } from './stock'
import { __ } from '../../data/translation'
import { useIsMobile } from '../../utils/useIsMobile'

const props = defineProps({
  // { id: item code, title: what the seller calls it ("Black · M"), onHand }.
  rows: { type: Array, required: true },
  // The product's low-stock level, so a low count reads amber as on the rest of the page.
  level: { type: Number, default: null },
})

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['received'])

const receiveAction = useAdminAction('inventory.receive_stock')
const currencySymbol = symbolFor()

// Side by side, several rows share one header instead of repeating both labels on every row;
// stacked on a phone, each row keeps its own.
const isMobile = useIsMobile()
const labelEachRow = computed(() => isMobile.value || props.rows.length === 1)

const drafts = reactive({})
const allVariants = reactive({ qty: '', rate: '' })
const showCost = ref(false)
const editedRows = { qty: new Set(), rate: new Set() }
let requestKey = ''

// Reset on every open rather than on mount: a dialog left half-filled and dismissed
// must not come back carrying the abandoned numbers.
watch(
  open,
  (isOpen) => {
    if (!isOpen) return
    for (const key of Object.keys(drafts)) delete drafts[key]
    for (const row of props.rows) drafts[row.id] = { qty: '', rate: '' }
    Object.assign(allVariants, { qty: '', rate: '' })
    showCost.value = false
    editedRows.qty.clear()
    editedRows.rate.clear()
    requestKey = newRequestKey()
  },
  { immediate: true },
)

// One size means the seller picked it to restock, so its quantity takes focus, on a phone sheet too.
// The dialog focuses itself first as it opens; this waits for that, so it is not taken back.
const body = ref(null)
function focusQuantity(framesLeft = 30) {
  const dialog = body.value?.closest('[role="dialog"]')
  if (dialog?.contains(document.activeElement)) dialog.querySelector('input')?.focus()
  else if (framesLeft) requestAnimationFrame(() => focusQuantity(framesLeft - 1))
}
watch(open, (isOpen) => {
  if (isOpen && (props.rows.length === 1 || !isMobile.value)) nextTick(() => focusQuantity())
})

async function addCost(event) {
  const dialog = event.currentTarget.closest('[role="dialog"]')
  showCost.value = true
  await nextTick()
  dialog.querySelector('input[data-cost]')?.focus()
}

function fillAllVariants(field, value) {
  allVariants[field] = value
  for (const row of props.rows) if (!editedRows[field].has(row.id)) drafts[row.id][field] = value
}

const lines = computed(() =>
  props.rows
    .filter((row) => Number(drafts[row.id]?.qty) > 0)
    .map((row) => ({ itemCode: row.id, qty: Number(drafts[row.id].qty), rate: drafts[row.id].rate })),
)

// Anything typed, a cost included, is work a stray Escape would throw away.
const isDirty = computed(() =>
  props.rows.some((row) => Boolean(drafts[row.id]?.qty) || Boolean(drafts[row.id]?.rate)),
)

const totalQty = computed(() => lines.value.reduce((sum, line) => sum + line.qty, 0))

const resultingStock = (row) => (row.onHand ?? 0) + Math.max(0, Number(drafts[row.id]?.qty) || 0)

async function receive() {
  if (!lines.value.length || receiveAction.loading) return
  const received_quantities = Object.fromEntries(lines.value.map((line) => [line.itemCode, line.qty]))
  const valuation_rates = Object.fromEntries(
    lines.value.filter((line) => line.rate !== '' && line.rate != null).map((line) => [line.itemCode, Number(line.rate)]),
  )

  const received = await trySubmit(receiveAction, {
    received_quantities,
    valuation_rates,
    request_key: requestKey,
  })
  if (!received) return

  open.value = false
  toast.success(__('Stock added'), {
    description:
      lines.value.length === 1
        ? __('Added {0}.', [totalQty.value])
        : __('Added {0} across {1} variants.', [totalQty.value, lines.value.length]),
  })
  emit('received')
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    :title="__('Add stock')"
    :description="__('Adds to what you already have.')"
    :primary-label="__('Add stock')"
    :primary-disabled="!lines.length"
    :reason="lines.length ? '' : __('Enter a quantity to add.')"
    :loading="receiveAction.loading"
    :dirty="isDirty"
    @submit="receive"
  >
    <div v-if="!labelEachRow" class="flex h-9 items-center gap-3 border-b border-outline-gray-1 text-sm text-ink-gray-6">
      <span class="flex-1">{{ __('Variant') }}</span>
      <span class="w-28">{{ __('Quantity to add') }}</span>
      <span class="w-40">
        <template v-if="showCost">{{ __('Cost per item (optional)') }}</template>
        <Button v-else class="-ms-2" variant="ghost" icon-left="lucide-plus" :label="__('Add cost')" @click="addCost" />
      </span>
    </div>
    <Button v-else-if="!showCost" class="mb-2 -ms-2" variant="ghost" icon-left="lucide-plus" :label="__('Add cost')" @click="addCost" />
    <div
      v-if="rows.length > 1"
      class="-mx-2 mb-3 grid grid-cols-2 gap-3 rounded-5 bg-surface-gray-1 p-2 sm:flex"
      :class="[labelEachRow ? 'sm:items-end' : 'sm:items-center', { 'mt-1.5': !labelEachRow }]"
    >
      <div class="col-span-2 min-w-0 sm:flex-1" :class="{ 'sm:pb-1.5': labelEachRow }">
        <p class="truncate text-base text-ink-gray-8">{{ __('All variants') }}</p>
        <p class="mt-0.5 text-sm text-ink-gray-6">{{ __('Fills every row below') }}</p>
      </div>
      <FormControl
        :model-value="allVariants.qty"
        class="sm:w-28"
        :class="{ 'max-sm:col-span-2': !showCost }"
        type="number"
        inputmode="numeric"
        min="0"
        placeholder="0"
        :label="labelEachRow ? __('Quantity to add') : ''"
        :aria-label="__('Quantity to add for every variant')"
        @update:model-value="fillAllVariants('qty', $event)"
      />
      <FormControl
        v-if="showCost"
        data-cost
        :model-value="allVariants.rate"
        class="sm:w-40"
        type="number"
        inputmode="decimal"
        min="0"
        :label="labelEachRow ? __('Cost per item (optional)') : ''"
        :aria-label="__('Cost per item for every variant')"
        @update:model-value="fillAllVariants('rate', $event)"
      >
        <template #prefix>
          <span class="text-base text-ink-gray-6">{{ currencySymbol }}</span>
        </template>
      </FormControl>
      <span v-else-if="!labelEachRow" class="w-40" />
    </div>
    <div ref="body" class="divide-y divide-outline-gray-1">
      <!-- One labelled row lines its inputs up on their bottom edge, under their labels; rows under
           the shared header have no labels, so their inputs centre on the name and stock lines. -->
      <div
        v-for="row in rows"
        :key="row.id"
        class="grid grid-cols-2 gap-3 py-3 first:pt-0 last:pb-0 sm:flex"
        :class="labelEachRow ? 'sm:items-end' : 'sm:items-center'"
      >
        <div class="col-span-2 min-w-0 sm:flex-1" :class="{ 'sm:pb-1.5': labelEachRow }">
          <p class="truncate text-base text-ink-gray-8">{{ row.title }}</p>
          <p v-if="Number(drafts[row.id]?.qty) > 0" class="mt-0.5 text-sm text-ink-gray-6 tabular-nums">
            {{ __('{0} in stock → {1}', [row.onHand ?? 0, resultingStock(row)]) }}
          </p>
          <p v-else class="mt-0.5 text-sm tabular-nums" :class="stockTone(row.onHand, level) || 'text-ink-gray-6'">
            {{ stockText(row.onHand, level) }}
          </p>
        </div>
        <FormControl
          v-model="drafts[row.id].qty"
          class="sm:w-28"
          :class="{ 'max-sm:col-span-2': !showCost }"
          type="number"
          inputmode="numeric"
          min="0"
          placeholder="0"
          :label="labelEachRow ? __('Quantity to add') : ''"
          :aria-label="__('Quantity to add for {0}', [row.title])"
          @update:model-value="editedRows.qty.add(row.id)"
        />
        <FormControl
          v-if="showCost"
          data-cost
          v-model="drafts[row.id].rate"
          class="sm:w-40"
          type="number"
          inputmode="decimal"
          min="0"
          :label="labelEachRow ? __('Cost per item (optional)') : ''"
          :aria-label="__('Cost per item for {0}', [row.title])"
          @update:model-value="editedRows.rate.add(row.id)"
        >
          <template #prefix>
            <span class="text-base text-ink-gray-6">{{ currencySymbol }}</span>
          </template>
        </FormControl>
        <span v-else-if="!labelEachRow" class="w-40" />
      </div>
    </div>
  </FormDialog>
</template>

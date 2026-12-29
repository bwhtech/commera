<script setup>
import { computed, ref, watch } from 'vue'
import { Button, FormControl, Skeleton } from 'frappe-ui'
import HsnPicker from './HsnPicker.vue'
import { useAdminRead } from '../../data/api'
import { openSettings } from '../../ia/settings'
import { __ } from '../../data/translation'

const props = defineProps({
  draft: { type: Object, required: true },
  product: { type: Object, required: true },
  layout: { type: String, default: 'stacked' },
})

const open = ref(false)
const touchedHsn = ref(false)
const autoOpened = ref(false)

const tax = computed(() => props.product.tax ?? {})
const taxOptions = useAdminRead('taxes.get_product_tax_options', {
  params: () => ({ hint: [props.product.title, props.product.category].filter(Boolean).join(' ') }),
  refetch: true,
  quiet: true,
})

const isInitialLoading = computed(() => taxOptions.loading && !taxOptions.data)
const showHsn = computed(() => Boolean(taxOptions.data?.show_hsn))
const hsnRequired = computed(() => Boolean(taxOptions.data?.hsn_required))
const hsnSuggestions = computed(() => taxOptions.data?.hsn_suggestions ?? [])
const hsnMissing = computed(() => showHsn.value && hsnRequired.value && !String(props.draft.gst_hsn_code ?? '').trim())

const taxesOff = computed(() => taxOptions.data && !taxOptions.data.taxes_enabled)
const suggestedHsn = computed(() => (!props.draft.gst_hsn_code && tax.value.suggested_hsn) || null)

const inheritedRateLabel = computed(() => {
  const inherited = tax.value.inherited_tax_template
  if (!inherited) return ''
  const match = (taxOptions.data?.rates ?? []).find((row) => row.value === inherited)
  return match?.label || inherited
})

// No rate of its own: the category's rate applies, else the store or market rate on the cart.
const defaultRateLabel = computed(() =>
  inheritedRateLabel.value
    ? __('From {0} · {1}', [tax.value.inherited_from, inheritedRateLabel.value])
    : __('Store rate'),
)

const rateOptions = computed(() => {
  const rates = taxOptions.data?.rates ?? []
  const options = [{ label: defaultRateLabel.value, value: '' }, ...rates.map((row) => ({ label: row.label, value: row.value }))]
  if (props.draft.tax_template && !rates.some((row) => row.value === props.draft.tax_template)) {
    options.push({ label: props.draft.tax_template, value: props.draft.tax_template })
  }
  return options
})

const isGiftCard = computed(() => Boolean(props.product.is_gift_card))

const activeRateLabel = computed(() => {
  if (isGiftCard.value) return __('No tax')
  if (!props.draft.tax_template) return defaultRateLabel.value
  const match = (taxOptions.data?.rates ?? []).find((row) => row.value === props.draft.tax_template)
  return match?.label || props.draft.tax_template
})

const hsnError = computed(() => (hsnMissing.value && touchedHsn.value ? __('Select an HSN / SAC code.') : ''))
const hsnWarning = computed(() => (hsnMissing.value && !touchedHsn.value ? __('Required for GST invoices.') : ''))

const pricingLinkLabel = computed(() => {
  if (!taxOptions.data?.taxes_enabled) return taxOptions.data ? __('Set up taxes') : ''
  return taxOptions.data.prices_include_tax ? __('Prices include tax') : __('Tax added at checkout')
})

function onHsnChange(value) {
  touchedHsn.value = true
  props.draft.gst_hsn_code = value
}

watch(
  hsnMissing,
  (missing) => {
    if (missing && !autoOpened.value) {
      open.value = true
      autoOpened.value = true
    }
  },
  { immediate: true },
)
</script>

<template>
  <section
    id="product-tax"
    :class="
      layout === 'rail'
        ? 'border-b border-outline-gray-1 px-4 py-4'
        : 'scroll-mt-4 overflow-hidden rounded-5 border border-outline-gray-1'
    "
    :aria-label="__('Tax')"
  >
    <button
      type="button"
      class="flex w-full justify-between gap-2 text-start transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      :class="
        layout === 'rail'
          ? '-mx-1.5 -my-1 w-[calc(100%+0.75rem)] items-start rounded-4 px-1.5 py-1 hover:bg-surface-gray-1'
          : 'min-h-12 items-center px-4 py-2.5 hover:bg-surface-gray-1 focus-visible:ring-inset'
      "
      :aria-expanded="open"
      @click="open = !open"
    >
      <div class="min-w-0 flex-1">
        <span :class="layout === 'rail' ? 'text-sm font-medium text-ink-gray-8' : 'text-lg-semibold text-ink-gray-8'">
          {{ __('Tax') }}
        </span>
        <div
          class="grid grid-cols-[minmax(0,1fr)] transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none"
          :class="!open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'"
        >
          <div class="min-w-0 overflow-hidden">
            <Skeleton v-if="isInitialLoading" class="mt-1.5 h-4 w-36 rounded-4" />
            <p v-else-if="taxOptions.error && !taxOptions.data" class="mt-0.5 text-sm text-ink-gray-6">
              {{ __('Unavailable') }}
            </p>
            <p v-else class="mt-0.5 truncate text-base tabular-nums text-ink-gray-8">
              <span>{{ activeRateLabel }}</span>
              <template v-if="showHsn && draft.gst_hsn_code">
                <span class="text-ink-gray-4"> · </span>
                <span class="text-ink-gray-6">{{ __('HSN {0}', [draft.gst_hsn_code]) }}</span>
              </template>
              <template v-else-if="hsnMissing">
                <span class="text-ink-gray-4"> · </span>
                <span class="font-medium text-ink-amber-7">{{ __('HSN required') }}</span>
              </template>
            </p>
          </div>
        </div>
      </div>
      <span
        :class="[
          'lucide-chevron-down size-4 shrink-0 text-ink-gray-4 transition-transform duration-200 motion-reduce:transition-none',
          layout === 'rail' && 'mt-0.5',
          open && 'rotate-180',
        ]"
        aria-hidden="true"
      />
    </button>

    <!-- Combobox and Select portal their menus to body, so overflow-hidden clips only the collapse transition. -->
    <div
      class="grid grid-cols-[minmax(0,1fr)] transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none"
      :class="open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'"
    >
      <div class="min-w-0 overflow-hidden" :inert="!open || undefined">
        <div
          class="space-y-4"
          :class="layout === 'rail' ? 'pt-3.5' : 'border-t border-outline-gray-1 px-4 py-4'"
        >
          <div v-if="isInitialLoading" class="space-y-3">
            <Skeleton class="h-7 w-full rounded-4" />
            <Skeleton class="h-7 w-full rounded-4" />
          </div>

          <div v-else-if="taxOptions.error && !taxOptions.data" class="space-y-2">
            <p class="text-sm text-ink-gray-6">{{ __('Tax options could not be loaded.') }}</p>
            <Button
              size="sm"
              variant="subtle"
              theme="gray"
              :label="__('Try again')"
              @click="taxOptions.reload()"
            />
          </div>

          <template v-else>
            <p v-if="isGiftCard" class="text-p-sm text-ink-gray-6">
              {{ __('Gift cards are sold without tax. Tax is charged when the card is spent.') }}
            </p>
            <FormControl
              v-else
              type="select"
              :label="__('Tax rate')"
              :model-value="draft.tax_template ?? ''"
              :options="rateOptions"
              class="[&_button]:max-sm:h-10"
              @update:model-value="(value) => (draft.tax_template = value ?? '')"
            />

            <HsnPicker
              v-if="showHsn"
              :model-value="draft.gst_hsn_code"
              :label-text="tax.gst_hsn_label"
              :hint="[draft.title, draft.category].filter(Boolean).join(' ')"
              :suggestions="hsnSuggestions"
              :required="hsnRequired"
              :warning="hsnWarning"
              :error="hsnError"
              @update:model-value="onHsnChange"
            />

            <div
              v-if="suggestedHsn"
              class="flex min-w-0 items-center justify-between gap-2 rounded-4 bg-surface-gray-1 px-2 py-1.5 text-sm"
            >
              <span class="min-w-0 truncate text-ink-gray-7">
                {{ __('Suggested {0} · {1}', [suggestedHsn.code, suggestedHsn.label]) }}
              </span>
              <Button size="sm" variant="ghost" :label="__('Use')" @click="onHsnChange(suggestedHsn.code)" />
            </div>

            <p v-if="taxesOff && !isGiftCard" class="text-sm text-ink-gray-6">
              {{ __('Taxes are off for your store. A rate set here applies once you turn them on.') }}
            </p>

            <button
              v-if="pricingLinkLabel && !isGiftCard"
              type="button"
              @click="openSettings('taxes')"
              class="inline-flex items-center gap-1 text-sm text-ink-gray-6 transition-colors hover:text-ink-gray-9 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 max-sm:-my-1.5 max-sm:py-1.5"
            >
              <span>{{ pricingLinkLabel }}</span>
              <span class="text-ink-gray-4">·</span>
              <span class="font-medium text-ink-gray-7">{{ __('Change') }}</span>
              <span class="lucide-chevron-right size-3.5 text-ink-gray-5 rtl:-scale-x-100" aria-hidden="true" />
            </button>
          </template>
        </div>
      </div>
    </div>
  </section>
</template>

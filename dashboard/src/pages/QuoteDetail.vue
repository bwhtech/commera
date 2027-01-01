<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useDebounceFn } from '@vueuse/core'
import { usePageQuery } from '../utils/pageWidth'
import {
  Alert,
  Breadcrumbs,
  Button,
  DatePicker,
  Dialog,
  Dropdown,
  ScrollArea,
  Skeleton,
  Textarea,
  TextInput,
  toast,
} from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import StatusBadge from '../components/StatusBadge.vue'
import EmptyState from '../components/EmptyState.vue'
import Thumb from '../components/Thumb.vue'
import QuoteRail from '../components/quote/QuoteRail.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { errorMessage } from '../data/errors'
import {
  discountMoney,
  longDate,
  moneyIn,
  quoteDisplayId,
  quoteStatusKey,
  symbolFor,
} from '../data/format'
import { orderRoute, quoteRoute } from '../ia/routes'
import { __ } from '../data/translation'
import { askConfirm } from '../utils/confirmDialog'
import { useIsMobile } from '../utils/useIsMobile'
import { listRoute } from '../utils/useListQuery'
import { useUnsavedGuard } from '../utils/useUnsavedGuard'

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()
const hasRail = usePageQuery('(min-width: 1280px)')

const quoteRequest = useAdminRead('b2b.get_quote', {
  params: () => ({ quote: route.params.id }),
  refetch: true,
})
const quote = computed(() => quoteRequest.data)

const previewAction = useAdminAction('b2b.save_quote_pricing', { quiet: true })
const saveAction = useAdminAction('b2b.save_quote_pricing')
const sendAction = useAdminAction('b2b.send_quote')
const reviseAction = useAdminAction('b2b.revise_quote')
const declineAction = useAdminAction('b2b.decline_quote')

const draftLines = ref([])
const shippingCharge = ref('0')
const validTill = ref('')
const merchantNote = ref('')
const savedSnapshot = ref('')
const previewSummary = ref(null)

const declineOpen = ref(false)
const declineReason = ref('')

function serializeDraft() {
  return JSON.stringify({
    items: draftLines.value.map((line) => [line.name, Number(line.qty || 0), Number(line.rate || 0)]),
    shippingCharge: Number(shippingCharge.value || 0),
    validTill: validTill.value,
    merchantNote: merchantNote.value,
  })
}

watch(
  quote,
  (data) => {
    if (!data) return
    draftLines.value = (data.items ?? []).map((item) => ({
      ...item,
      qty: Number(item.qty),
      rate: Number(item.rate),
      list_rate: Number(item.list_rate ?? item.rate),
    }))
    shippingCharge.value =
      data.status === 'Requested' && !Number(data.shipping_charge)
        ? ''
        : String(Number(data.shipping_charge || 0))
    validTill.value = data.valid_till || ''
    merchantNote.value = data.merchant_note || ''
    previewSummary.value = data.summary || null
    savedSnapshot.value = serializeDraft()
  },
  { immediate: true },
)

const isDirty = computed(() => Boolean(quote.value?.can_edit && serializeDraft() !== savedSnapshot.value))
const isBusy = computed(
  () => saveAction.loading || sendAction.loading || reviseAction.loading || declineAction.loading,
)

const displayId = computed(() => quoteDisplayId(quote.value?.name || route.params.id))
const currencySymbol = computed(() => symbolFor(quote.value?.currency))
const activeSummary = computed(() => previewSummary.value || quote.value?.summary || {})

const draftSavings = computed(() =>
  draftLines.value.reduce((sum, line) => {
    const diff = Number(line.list_rate || 0) - Number(line.rate || 0)
    return diff > 0 ? sum + diff * Number(line.qty || 0) : sum
  }, 0),
)

const taxLines = computed(() => activeSummary.value?.taxes ?? [])

const codFeeNote = computed(() => {
  const codFee = activeSummary.value.cod_fee
  if (!codFee) return ''
  const amounts = [moneyIn(codFee.amount, quote.value.currency), moneyIn(codFee.total, quote.value.currency)]
  return quote.value.sales_order
    ? __('The order includes a cash on delivery fee of {0}. Order total: {1}.', amounts)
    : __('If the buyer chooses cash on delivery, a fee of {0} is added and they pay {1}.', amounts)
})

const breadcrumbs = computed(() =>
  isMobile.value
    ? [{ label: displayId.value }]
    : [{ label: __('Quotes'), route: listRoute('/quotes') }, { label: displayId.value }],
)

const isRequested = computed(() => quote.value?.status === 'Requested')
const closeActionLabel = computed(() => (isRequested.value ? __('Decline request') : __('Withdraw quote')))

const mobileMoreActions = computed(() => {
  if (!quote.value) return []
  const items = []
  if (quote.value.can_edit && isDirty.value) {
    items.push({
      label: __('Save draft'),
      icon: 'lucide-save',
      disabled: isBusy.value,
      onClick: saveDraft,
    })
  }
  if (quote.value.can_decline) {
    items.push({
      label: closeActionLabel.value,
      icon: 'lucide-x',
      theme: 'red',
      disabled: isBusy.value,
      onClick: () => (declineOpen.value = true),
    })
  }
  return items
})

function buildPayload(extra = {}) {
  return {
    quote: quote.value.name,
    items: JSON.stringify(
      draftLines.value.map((line) => ({
        name: line.name,
        qty: Math.max(1, Math.round(Number(line.qty) || 1)),
        rate: Math.max(0, Number(line.rate) || 0),
      })),
    ),
    shipping_charge: Math.max(0, Number(shippingCharge.value) || 0),
    valid_till: validTill.value || undefined,
    merchant_note: merchantNote.value,
    ...extra,
  }
}

const refreshPreview = useDebounceFn(async () => {
  if (!quote.value?.can_edit) return
  try {
    const updated = await previewAction.submit(buildPayload({ preview_only: 1 }))
    if (updated?.summary) previewSummary.value = updated.summary
  } catch {
    // Keep last valid summary while editing invalid intermediate numbers.
  }
}, 250)

function onPricingChange() {
  refreshPreview()
}

function lineDiscountPercent(line) {
  const list = Number(line.list_rate || 0)
  const rate = Number(line.rate || 0)
  if (!list || rate >= list) return 0
  return Math.round(((list - rate) / list) * 100)
}

function formatAttributes(attributes) {
  const entries = Object.entries(attributes || {})
  return entries.map(([key, value]) => `${key}: ${value}`).join(' · ')
}

// The read's data is readonly, so a write reloads the quote; a failed write has already toasted.
async function saveDraft() {
  if (!(await trySubmit(saveAction, buildPayload()))) return
  await quoteRequest.reload()
  toast.success(__('Draft saved'))
}

async function sendQuote() {
  if (!(await trySubmit(sendAction, buildPayload()))) return
  const result = sendAction.data
  const recipient = result?.contact_email || quote.value?.contact_email
  await quoteRequest.reload()
  if (result?.emailed && recipient) {
    toast.success(__('Quote sent and emailed to {0}', [recipient]))
  } else {
    toast.warning(
      __('Quote published. Email could not be sent — check email settings or share the quote with the buyer.'),
    )
  }
}

async function reviseQuote() {
  if (quote.value.status === 'Quoted') {
    const confirmed = await askConfirm({
      title: __('Cancel {0} and create a revision?', [displayId.value]),
      message: __(
        'This cancels {0} right away so the buyer cannot pay at the old prices, and opens a new draft you can edit and send.',
        [displayId.value],
      ),
      confirmLabel: __('Cancel and revise'),
      cancelLabel: __('Keep current quote'),
    })
    if (!confirmed) return
  }
  if (!(await trySubmit(reviseAction, { quote: quote.value.name }))) return
  toast.success(__('Draft revision created'))
  router.push(quoteRoute(reviseAction.data.name))
}

async function confirmDecline() {
  const wasRequested = isRequested.value
  const reason = declineReason.value.trim() || undefined
  if (!(await trySubmit(declineAction, { quote: quote.value.name, reason }))) return
  declineOpen.value = false
  declineReason.value = ''
  await quoteRequest.reload()
  toast.success(wasRequested ? __('Quote request declined') : __('Quote withdrawn'))
}

const declineActions = computed(() => [
  {
    label: isRequested.value ? __('Keep request') : __('Keep quote'),
    variant: 'subtle',
    theme: 'gray',
    onClick: () => (declineOpen.value = false),
  },
  { label: closeActionLabel.value, variant: 'solid', theme: 'red', loading: declineAction.loading, onClick: confirmDecline },
])

useUnsavedGuard({
  dirty: isDirty,
  title: __('Discard unsaved changes?'),
  message: __('Your quote edits have not been saved yet.'),
  confirmLabel: __('Discard'),
})
</script>

<template>
  <AppPageHeader :title="displayId" :back-to="listRoute('/quotes')">
    <template #title>
      <div class="flex min-w-0 items-center gap-2">
        <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
        <StatusBadge v-if="quote" class="shrink-0" :status="quoteStatusKey(quote.status)" />
      </div>
    </template>

    <template #actions>
      <template v-if="quote">
        <template v-if="!isMobile">
          <Button
            v-if="quote.can_decline"
            :label="closeActionLabel"
            variant="subtle"
            theme="gray"
            :disabled="isBusy"
            @click="declineOpen = true"
          />
          <Button
            v-if="quote.can_edit && isDirty"
            :label="__('Save draft')"
            variant="subtle"
            theme="gray"
            :disabled="isBusy"
            :loading="saveAction.loading"
            @click="saveDraft"
          />
        </template>
        <Button
          v-if="quote.can_send"
          :label="__('Send quote')"
          variant="solid"
          :disabled="isBusy"
          :loading="sendAction.loading"
          @click="sendQuote"
        />
        <Button
          v-else-if="quote.can_revise"
          :label="quote.status === 'Expired' ? __('Create revised draft') : __('Revise quote')"
          variant="solid"
          :disabled="isBusy"
          :loading="reviseAction.loading"
          @click="reviseQuote"
        />
        <Button
          v-else-if="quote.sales_order"
          :label="__('View order')"
          variant="subtle"
          theme="gray"
          icon-right="lucide-arrow-right rtl:-scale-x-100"
          @click="router.push(orderRoute(quote.sales_order))"
        />
        <Dropdown v-if="isMobile && mobileMoreActions.length" :options="mobileMoreActions" align="end">
          <Button
            icon="lucide-ellipsis"
            :label="__('More actions')"
            :disabled="isBusy"
            class="max-sm:relative max-sm:before:absolute max-sm:before:-inset-1"
          />
        </Dropdown>
      </template>
    </template>
  </AppPageHeader>

  <EmptyState
    v-if="quoteRequest.error"
    icon="lucide-triangle-alert"
    :title="__('Quote could not be loaded')"
    :description="errorMessage(quoteRequest.error)"
  >
    <Button :label="__('Try again')" variant="subtle" theme="gray" @click="quoteRequest.reload()" />
  </EmptyState>

  <PageBody v-else-if="quoteRequest.loading && !quote" width="wide">
    <div class="space-y-4">
      <Skeleton class="h-16 w-full rounded-5" />
      <Skeleton class="h-64 w-full rounded-5" />
    </div>
  </PageBody>

  <div v-else-if="quote" class="flex min-h-0 flex-1 overflow-hidden">
    <ScrollArea v-scroll-fade class="min-w-0 flex-1">
      <PageBody width="wide">
        <div class="space-y-5 pb-12">
          <Alert
            v-if="quote.status === 'Superseded' && quote.latest_quote"
            theme="blue"
            :title="__('Replaced by a newer revision')"
            :description="__('This version is closed. Continue on {0}.', [quote.latest_quote.display_id])"
          >
            <template #actions>
              <Button
                :label="__('Open {0}', [quote.latest_quote.display_id])"
                variant="subtle"
                theme="blue"
                size="sm"
                @click="router.push(quoteRoute(quote.latest_quote.name))"
              />
            </template>
          </Alert>

          <Alert
            v-else-if="quote.revision"
            theme="blue"
            :title="__('Revised from {0}', [quote.revision.previous_display_id])"
            :description="
              quote.revision.delta !== 0
                ? __('Total changed from {0} to {1}.', [
                    moneyIn(quote.revision.old_total, quote.currency),
                    moneyIn(quote.revision.new_total, quote.currency),
                  ])
                : quote.can_edit
                  ? __('Review updated terms and send when ready.')
                  : undefined
            "
          >
            <template #actions>
              <Button
                :label="__('View {0}', [quote.revision.previous_display_id])"
                icon-right="lucide-arrow-right rtl:-scale-x-100"
                variant="ghost"
                theme="blue"
                size="sm"
                class="-ms-2"
                @click="router.push(quoteRoute(quote.revision.previous_name))"
              />
            </template>
          </Alert>

          <Alert
            v-else-if="quote.status === 'Expired'"
            theme="amber"
            :title="__('Quote expired on {0}', [longDate(quote.valid_till)])"
            :description="__('Create a revision to set a new expiry date and resend.')"
          />

          <section class="overflow-hidden rounded-5 border border-outline-gray-1 bg-surface-base">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-outline-gray-1 px-4 py-3">
              <h2 class="text-lg-semibold text-ink-gray-8">
                {{ quote.status === 'Requested' ? __('Requested items') : __('Quoted items') }}
              </h2>
              <span class="text-sm text-ink-gray-6 tabular-nums">
                {{ draftLines.length === 1 ? __('1 item') : __('{0} items', [draftLines.length]) }}
              </span>
            </div>

            <div
              class="hidden grid-cols-[minmax(0,1fr)_5.5rem_9rem_7.5rem] items-center gap-4 border-b border-outline-gray-1 bg-surface-gray-1 px-4 py-2 text-xs font-medium text-ink-gray-6 sm:grid"
            >
              <span>{{ __('Item') }}</span>
              <span class="text-end">{{ __('Qty') }}</span>
              <span class="text-end">{{ __('Unit price') }}</span>
              <span class="text-end">{{ __('Total') }}</span>
            </div>

            <div class="divide-y divide-outline-gray-1">
              <div v-for="line in draftLines" :key="line.name" class="px-4 py-3.5">
                <div class="flex flex-col gap-3 sm:grid sm:grid-cols-[minmax(0,1fr)_5.5rem_9rem_7.5rem] sm:items-center sm:gap-4">
                  <div class="flex min-w-0 items-center gap-3">
                    <Thumb :image="line.image" size="size-10" />
                    <div class="min-w-0 flex-1">
                      <p class="line-clamp-2 text-base font-medium text-ink-gray-8 sm:truncate">{{ line.title }}</p>
                      <p class="truncate text-sm text-ink-gray-6 tabular-nums">
                        {{ line.item_code }}<template v-if="line.list_rate > 0 && quote.can_edit"> · {{ __('List {0}', [moneyIn(line.list_rate, quote.currency)]) }}</template>
                      </p>
                      <p v-if="formatAttributes(line.attributes)" class="mt-0.5 truncate text-xs text-ink-gray-5">
                        {{ formatAttributes(line.attributes) }}
                      </p>
                    </div>
                  </div>

                  <template v-if="quote.can_edit">
                    <div class="grid grid-cols-[4.5rem_minmax(0,1fr)_6rem] items-start gap-2.5 sm:contents">
                      <div>
                        <span class="mb-1 block text-xs text-ink-gray-6 sm:hidden">{{ __('Qty') }}</span>
                        <TextInput
                          v-model.number="line.qty"
                          type="number"
                          inputmode="numeric"
                          min="1"
                          :aria-label="__('Quantity for {0}', [line.title])"
                          class="w-full [&_input]:text-end [&_input]:tabular-nums"
                          @update:model-value="onPricingChange"
                        />
                      </div>
                      <div>
                        <span class="mb-1 block text-xs text-ink-gray-6 sm:hidden">{{ __('Unit price') }}</span>
                        <TextInput
                          v-model.number="line.rate"
                          type="number"
                          inputmode="decimal"
                          min="0"
                          step="0.01"
                          :aria-label="__('Unit price for {0}', [line.title])"
                          class="w-full [&_input]:text-end [&_input]:tabular-nums"
                          @update:model-value="onPricingChange"
                        >
                          <template #prefix>
                            <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
                          </template>
                        </TextInput>
                        <p v-if="lineDiscountPercent(line) > 0" class="mt-1 text-end text-xs text-ink-green-7 tabular-nums">
                          {{ __('{0}% off list', [lineDiscountPercent(line)]) }}
                        </p>
                      </div>
                      <div class="text-end">
                        <span class="mb-1 block text-xs text-ink-gray-6 sm:hidden">{{ __('Total') }}</span>
                        <p class="flex h-7 items-center justify-end text-base font-medium text-ink-gray-8 tabular-nums sm:h-auto">
                          {{ moneyIn(Number(line.qty || 0) * Number(line.rate || 0), quote.currency) }}
                        </p>
                      </div>
                    </div>
                  </template>

                  <template v-else>
                    <div class="grid grid-cols-3 items-baseline gap-2 text-sm sm:contents">
                      <div class="sm:text-end">
                        <span class="block text-xs text-ink-gray-5 sm:hidden">{{ __('Qty') }}</span>
                        <span class="text-ink-gray-7 tabular-nums">{{ line.qty }}</span>
                      </div>
                      <div class="text-ink-gray-7 tabular-nums sm:text-end">
                        <span class="block text-xs text-ink-gray-5 sm:hidden">{{ __('Unit price') }}</span>
                        <span>{{ moneyIn(line.rate, quote.currency) }}</span>
                        <p v-if="lineDiscountPercent(line) > 0" class="text-xs text-ink-green-7">
                          {{ __('{0}% off list', [lineDiscountPercent(line)]) }}
                        </p>
                      </div>
                      <div class="text-end">
                        <span class="block text-xs text-ink-gray-5 sm:hidden">{{ __('Total') }}</span>
                        <p class="text-base font-medium text-ink-gray-9 tabular-nums">
                          {{ moneyIn(line.amount, quote.currency) }}
                        </p>
                      </div>
                    </div>
                  </template>
                </div>
              </div>
            </div>

            <div class="border-t border-outline-gray-1 bg-surface-gray-1/60 px-4 py-4">
              <dl
                class="ms-auto max-w-xs space-y-1.5 text-sm transition-opacity duration-150 motion-reduce:transition-none"
                :class="{ 'opacity-60': previewAction.loading }"
              >
                <div class="flex justify-between gap-3">
                  <dt class="text-ink-gray-6">{{ __('Subtotal') }}</dt>
                  <dd class="text-ink-gray-8 tabular-nums">
                    {{ moneyIn(activeSummary.subtotal ?? quote.subtotal, quote.currency) }}
                  </dd>
                </div>
                <div class="flex justify-between gap-3">
                  <dt class="text-ink-gray-6">{{ __('Shipping') }}</dt>
                  <dd
                    class="tabular-nums"
                    :class="isRequested && !quote.can_edit && Number(activeSummary.shipping || 0) <= 0 ? 'text-ink-gray-5' : 'text-ink-gray-8'"
                  >
                    {{
                      Number(activeSummary.shipping || 0) > 0
                        ? moneyIn(activeSummary.shipping, quote.currency)
                        : isRequested && !quote.can_edit
                          ? __('Set when quoted')
                          : __('Free')
                    }}
                  </dd>
                </div>
                <div v-for="(taxRow, idx) in taxLines" :key="idx" class="flex justify-between gap-3">
                  <dt class="text-ink-gray-6">
                    {{ taxRow.description || taxRow.label }}<span v-if="taxRow.included" class="text-ink-gray-5"> ({{ __('included') }})</span>
                  </dt>
                  <dd class="text-ink-gray-8 tabular-nums">{{ moneyIn(taxRow.amount, quote.currency) }}</dd>
                </div>
                <div v-if="activeSummary.rounding_adjustment" class="flex justify-between gap-3">
                  <dt class="text-ink-gray-6">{{ __('Rounding') }}</dt>
                  <dd class="text-ink-gray-8 tabular-nums">
                    {{
                      activeSummary.rounding_adjustment < 0
                        ? discountMoney(Math.abs(activeSummary.rounding_adjustment), (n) => moneyIn(n, quote.currency))
                        : moneyIn(activeSummary.rounding_adjustment, quote.currency)
                    }}
                  </dd>
                </div>
                <div class="flex justify-between gap-3 border-t border-outline-gray-2 pt-2 text-base font-semibold text-ink-gray-9">
                  <dt>{{ isRequested ? __('Estimated total') : __('Total') }}</dt>
                  <dd class="tabular-nums">{{ moneyIn(activeSummary.total ?? quote.grand_total, quote.currency) }}</dd>
                </div>
              </dl>
              <p v-if="codFeeNote" class="ms-auto mt-1.5 max-w-xs text-end text-sm text-ink-gray-6 tabular-nums">
                {{ codFeeNote }}
              </p>
              <p v-if="draftSavings > 0" class="ms-auto mt-1.5 max-w-xs text-end text-xs font-medium text-ink-green-7 tabular-nums">
                {{ __('{0} off regular price', [moneyIn(draftSavings, quote.currency)]) }}
              </p>
            </div>
          </section>

          <section
            v-if="quote.can_edit || quote.merchant_note"
            class="space-y-4 rounded-5 border border-outline-gray-1 bg-surface-base p-4"
          >
            <h2 class="text-lg-semibold text-ink-gray-8">
              {{ quote.can_edit ? __('Quote details') : __('Seller note') }}
            </h2>

            <template v-if="quote.can_edit">
              <div class="grid gap-4 sm:grid-cols-2">
                <div>
                  <label for="quote-shipping-fee" class="mb-1.5 block text-sm font-medium text-ink-gray-7">{{ __('Shipping fee') }}</label>
                  <TextInput
                    id="quote-shipping-fee"
                    v-model="shippingCharge"
                    type="number"
                    inputmode="decimal"
                    min="0"
                    step="0.01"
                    placeholder="0"
                    @update:model-value="onPricingChange"
                  >
                    <template #prefix>
                      <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
                    </template>
                  </TextInput>
                  <p class="mt-1 text-xs text-ink-gray-5">{{ __('Leave blank or 0 for free shipping.') }}</p>
                </div>

                <div>
                  <label for="quote-valid-till" class="mb-1.5 block text-sm font-medium text-ink-gray-7">{{ __('Valid until') }}</label>
                  <DatePicker
                    id="quote-valid-till"
                    v-model="validTill"
                    format="MMM D, YYYY"
                  />
                  <p class="mt-1 text-xs text-ink-gray-5">{{ __('Defaults to 14 days from today if left blank.') }}</p>
                </div>
              </div>

              <div>
                <label for="quote-merchant-note" class="mb-1.5 block text-sm font-medium text-ink-gray-7">{{ __('Note to buyer') }}</label>
                <Textarea
                  id="quote-merchant-note"
                  v-model="merchantNote"
                  :rows="3"
                  :placeholder="__('Delivery timeline, volume terms, or packaging details')"
                />
              </div>
            </template>

            <p v-else class="whitespace-pre-line text-sm text-ink-gray-8">{{ quote.merchant_note }}</p>
          </section>

          <div
            v-if="!hasRail"
            class="overflow-hidden rounded-5 border border-outline-gray-1 bg-surface-base"
          >
            <QuoteRail :quote="quote" stacked />
          </div>
        </div>
      </PageBody>
    </ScrollArea>

    <aside
      v-if="hasRail"
      class="w-76 shrink-0 border-s border-outline-gray-1 bg-surface-base"
    >
      <ScrollArea v-scroll-fade class="h-full">
        <QuoteRail :quote="quote" />
      </ScrollArea>
    </aside>
  </div>

  <Dialog v-model:open="declineOpen" :title="closeActionLabel" :actions="declineActions">
    <p class="mb-3 text-sm text-ink-gray-6">
      {{
        isRequested
          ? __('Closes this request permanently. The buyer is not emailed — they will see it marked Declined in their account.')
          : __('Cancels {0} so the buyer can no longer pay at these prices. This cannot be undone, and the buyer is not emailed.', [displayId])
      }}
    </p>
    <Textarea
      v-model="declineReason"
      :rows="2"
      :placeholder="__('Internal note (optional — saved in ERPNext, not shown to the buyer)')"
    />
  </Dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { useMediaQuery } from '@vueuse/core'
import { Badge, Breadcrumbs, Button, DatePicker, Dialog, Dropdown, ScrollArea, Select, Skeleton, Textarea, TextInput, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResponsiveButton from '../components/ResponsiveButton.vue'
import StatusBadge from '../components/StatusBadge.vue'
import EmptyState from '../components/EmptyState.vue'
import Thumb from '../components/Thumb.vue'
import QuoteRail from '../components/quote/QuoteRail.vue'
import { useAdminAction, useAdminRead } from '../data/api'
import { erpnextLink } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { discountMoney, formatGroupedNumber, longDate, moneyIn, quoteDisplayId, symbolFor } from '../data/format'
import { customerRoute, orderRoute } from '../ia/routes'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'
import { listRoute } from '../utils/useListQuery'

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()
const hasRail = useMediaQuery('(min-width: 1280px)')

const quoteRequest = useAdminRead('b2b.get_quote', {
  params: () => ({ quote: route.params.id }),
  refetch: true,
})
const quote = computed(() => quoteRequest.data)

const saveAction = useAdminAction('b2b.save_quote_pricing')
const sendAction = useAdminAction('b2b.send_quote')
const convertAction = useAdminAction('b2b.convert_quote_to_order')
const declineAction = useAdminAction('b2b.decline_quote')

const draftLines = ref([])
const validTill = ref('')
const paymentTerms = ref('')
const merchantNote = ref('')
const savedSnapshot = ref('')

const declineOpen = ref(false)
const declineReason = ref('')
const leaveOpen = ref(false)
const pendingDestination = ref(null)
const allowLeaveOnce = ref(false)
const focusedRateLine = ref(null)
const rateDrafts = ref({})

function rateDisplay(line) {
  if (focusedRateLine.value === line.name) {
    return rateDrafts.value[line.name] ?? ''
  }
  return Number(line.rate) === 0 ? '0' : formatGroupedNumber(line.rate)
}

function onRateFocus(line) {
  focusedRateLine.value = line.name
  rateDrafts.value[line.name] = line.rate === '' || line.rate == null ? '' : String(line.rate)
}

function onRateBlur(line) {
  const cleaned = String(rateDrafts.value[line.name] ?? '').replace(/,/g, '').trim()
  const parsed = Number(cleaned)
  if (cleaned === '') {
    line.rate = 0
  } else if (!Number.isNaN(parsed) && parsed >= 0) {
    line.rate = parsed
  }
  focusedRateLine.value = null
  delete rateDrafts.value[line.name]
}

function onRateInput(line, value) {
  const raw = String(value ?? '')
  rateDrafts.value[line.name] = raw
  const cleaned = raw.replace(/,/g, '').trim()
  if (cleaned === '') {
    line.rate = 0
    return
  }
  const parsed = Number(cleaned)
  if (!Number.isNaN(parsed) && parsed >= 0) {
    line.rate = parsed
  }
}

function currentSnapshot() {
  return JSON.stringify({
    items: draftLines.value.map((line) => [line.name, Number(line.qty || 0), Number(line.rate || 0)]),
    validTill: validTill.value,
    paymentTerms: paymentTerms.value,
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
      list_rate: Number(item.list_rate ?? item.price_list_rate ?? item.rate),
    }))
    validTill.value = data.valid_till || ''
    paymentTerms.value = data.payment_terms || ''
    merchantNote.value = data.merchant_note || ''
    savedSnapshot.value = currentSnapshot()
  },
  { immediate: true },
)

const isDirty = computed(() => Boolean(quote.value?.can_edit && currentSnapshot() !== savedSnapshot.value))
const isBusy = computed(
  () => saveAction.loading || sendAction.loading || convertAction.loading || declineAction.loading,
)

const displayId = computed(() => quoteDisplayId(quote.value?.name || route.params.id))
const currencySymbol = computed(() => symbolFor(quote.value?.currency))
const hasTerms = computed(() => Boolean(quote.value?.can_edit ? paymentTerms.value : quote.value?.payment_terms))

const draftSubtotal = computed(() =>
  draftLines.value.reduce((sum, line) => sum + Number(line.qty || 0) * Number(line.rate || 0), 0),
)

const draftSavings = computed(() =>
  draftLines.value.reduce((sum, line) => {
    const diff = Number(line.list_rate || 0) - Number(line.rate || 0)
    return diff > 0 ? sum + diff * Number(line.qty || 0) : sum
  }, 0),
)

const draftTotal = computed(() =>
  quote.value?.can_edit
    ? draftSubtotal.value + Number(quote.value.tax || 0)
    : Number(quote.value?.grand_total || 0),
)

const creditShortfall = computed(() => {
  const credit = quote.value?.credit
  if (!credit?.credit_limit || !hasTerms.value || credit.bypass || quote.value?.sales_order) return 0
  return Math.max(draftTotal.value - Number(credit.available || 0), 0)
})

const paymentTermsOptions = computed(() => [
  { label: __('None'), value: '' },
  ...(quote.value?.payment_terms_options ?? []).map((name) => ({ label: name, value: name })),
])

const breadcrumbs = computed(() => [
  { label: __('Quotes'), route: listRoute('/quotes') },
  { label: displayId.value },
])

const moreActions = computed(() => {
  const options = []
  if (quote.value?.can_decline) {
    options.push({
      label: __('Decline quote'),
      icon: 'lucide-x-circle',
      theme: 'red',
      onClick: () => {
        declineReason.value = ''
        declineOpen.value = true
      },
    })
  }
  return [
    options.length ? { group: __('Quote'), options } : null,
    {
      group: 'ERPNext',
      hideLabel: true,
      options: [
        {
          label: __('Open full record'),
          icon: 'lucide-external-link',
          onClick: () => window.open(erpnextLink('Quotation', quote.value.name), '_blank', 'noopener'),
        },
      ],
    },
  ].filter(Boolean)
})

onBeforeRouteLeave((to) => {
  if (allowLeaveOnce.value || !isDirty.value) {
    allowLeaveOnce.value = false
    return true
  }
  pendingDestination.value = to.fullPath
  leaveOpen.value = true
  return false
})

function confirmLeave() {
  allowLeaveOnce.value = true
  leaveOpen.value = false
  if (pendingDestination.value) router.push(pendingDestination.value)
}

function statusKey(status) {
  return String(status || 'requested').toLowerCase()
}

function lineDiscountPercent(line) {
  const listRate = Number(line.list_rate || 0)
  const rate = Number(line.rate || 0)
  if (!(listRate > rate && listRate > 0)) return 0
  return Math.round(((listRate - rate) / listRate) * 100)
}

function serializedItems() {
  return JSON.stringify(
    draftLines.value.map((line) => ({
      name: line.name,
      qty: Number(line.qty),
      rate: Number(line.rate),
    })),
  )
}

async function saveDraft() {
  const updated = await saveAction.submit({
    quote: quote.value.name,
    items: serializedItems(),
    valid_till: validTill.value,
    payment_terms: paymentTerms.value,
    merchant_note: merchantNote.value,
  })
  if (updated) {
    quoteRequest.data = updated
    toast.success(__('Draft saved'))
  }
}

async function sendToBuyer() {
  const updated = await sendAction.submit({
    quote: quote.value.name,
    items: serializedItems(),
    valid_till: validTill.value,
    payment_terms: paymentTerms.value,
    merchant_note: merchantNote.value,
  })
  if (updated) {
    quoteRequest.data = updated
    toast.success(__('Quote sent to buyer'))
  }
}

async function convertToOrder() {
  const res = await convertAction.submit({ quote: quote.value.name })
  if (res?.sales_order) {
    toast.success(__('Order {0} created from quote', [res.sales_order]))
    router.push(orderRoute(res.sales_order))
  }
}

async function confirmDecline() {
  const updated = await declineAction.submit({
    quote: quote.value.name,
    reason: declineReason.value.trim() || undefined,
  })
  if (updated) {
    declineOpen.value = false
    quoteRequest.data = updated
    toast.success(__('Quote declined'))
  }
}
</script>

<template>
  <template v-if="quote">
    <AppPageHeader :title="displayId" :back-to="listRoute('/quotes')">
      <template #title>
        <div class="flex min-w-0 items-center gap-2">
          <h1
            v-if="isMobile"
            class="max-w-36 truncate text-lg-semibold text-ink-gray-8"
            :title="displayId"
          >
            {{ displayId }}
          </h1>
          <Breadcrumbs v-else class="min-w-0" :items="breadcrumbs" />
          <StatusBadge class="shrink-0" :status="statusKey(quote.status)" />
          <Badge
            v-if="isDirty"
            class="hidden shrink-0 sm:inline-flex"
            :label="__('Unsaved')"
            theme="blue"
            variant="subtle"
          />
        </div>
      </template>
      <template #actions>
        <ResponsiveButton
          v-if="quote.can_edit && isDirty"
          :label="__('Save draft')"
          icon="lucide-save"
          variant="subtle"
          theme="gray"
          :loading="saveAction.loading"
          :disabled="isBusy"
          @click="saveDraft"
        />
        <Button
          v-if="quote.can_send"
          :label="isMobile ? __('Send') : __('Send quote')"
          variant="solid"
          :loading="sendAction.loading"
          :disabled="isBusy"
          @click="sendToBuyer"
        />
        <Button
          v-else-if="quote.can_convert"
          :label="isMobile ? __('Convert') : __('Convert to order')"
          variant="solid"
          :loading="convertAction.loading"
          :disabled="isBusy"
          @click="convertToOrder"
        />
        <Button
          v-else-if="quote.sales_order"
          :label="__('View order')"
          variant="solid"
          :route="orderRoute(quote.sales_order)"
        />
        <Dropdown :options="moreActions" align="end">
          <Button icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
      </template>
    </AppPageHeader>

    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <PageBody width="narrow">
          <div class="space-y-6 pb-16 sm:pb-10">
            <section
              v-if="creditShortfall > 0"
              class="flex items-start gap-2.5 rounded-5 border border-outline-amber-2 bg-surface-amber-1 px-4 py-3 text-sm text-ink-amber-8"
              role="alert"
            >
              <span class="lucide-triangle-alert mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div class="min-w-0">
                <p class="font-medium">
                  {{ __('Quote exceeds available credit by {0}', [moneyIn(creditShortfall, quote.currency)]) }}
                </p>
                <p class="mt-0.5 text-ink-amber-7">
                  <router-link :to="customerRoute(quote.customer)" class="font-medium underline underline-offset-2">
                    {{ __('Raise the credit limit') }}
                  </router-link>
                  {{ __('or switch this quote off invoice terms so the buyer can accept it.') }}
                </p>
              </div>
            </section>

            <section
              v-if="quote.buyer_note"
              class="rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-4"
            >
              <p class="text-sm font-medium text-ink-gray-7">{{ __('Buyer note') }}</p>
              <p class="mt-1 whitespace-pre-line text-base text-ink-gray-8">{{ quote.buyer_note }}</p>
            </section>

            <section class="overflow-hidden rounded-5 border border-outline-gray-1">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-outline-gray-1 px-4 py-3">
                <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Quoted items') }}</h2>
                <span class="text-sm text-ink-gray-6 tabular-nums">
                  {{ draftLines.length === 1 ? __('1 line') : __('{0} lines', [draftLines.length]) }}
                </span>
              </div>

              <div
                class="hidden grid-cols-[minmax(0,1fr)_5.5rem_8.5rem_7.5rem] items-center gap-4 border-b border-outline-gray-1 bg-surface-gray-1 px-4 py-2 text-xs font-medium text-ink-gray-6 sm:grid"
              >
                <span>{{ __('Item') }}</span>
                <span :class="quote.can_edit ? 'text-start' : 'text-end'">{{ __('Qty') }}</span>
                <span :class="quote.can_edit ? 'text-start' : 'text-end'">{{ __('Unit price') }}</span>
                <span class="text-end">{{ __('Total') }}</span>
              </div>

              <div class="divide-y divide-outline-gray-1">
                <div
                  v-for="line in draftLines"
                  :key="line.name"
                  class="px-4 py-3.5"
                >
                  <div class="flex flex-col gap-3 sm:grid sm:grid-cols-[minmax(0,1fr)_5.5rem_8.5rem_7.5rem] sm:items-center sm:gap-4">
                    <div class="flex min-w-0 items-center gap-3">
                      <Thumb :image="line.image" size="size-10" />
                      <div class="min-w-0 flex-1">
                        <p class="line-clamp-2 text-base font-medium text-ink-gray-8 sm:truncate">{{ line.title }}</p>
                        <p class="truncate text-sm text-ink-gray-6 tabular-nums">
                          {{ line.item_code }}<template v-if="line.list_rate > 0 && quote.can_edit"> · {{ __('List {0}', [moneyIn(line.list_rate, quote.currency)]) }}</template>
                        </p>
                      </div>
                    </div>

                    <template v-if="quote.can_edit">
                      <div class="grid grid-cols-[4.5rem_minmax(0,1fr)_5.5rem] items-end gap-2.5 sm:contents">
                        <div>
                          <span class="mb-1 block text-xs text-ink-gray-6 sm:hidden">{{ __('Qty') }}</span>
                          <TextInput
                            v-model.number="line.qty"
                            type="number"
                            inputmode="numeric"
                            min="1"
                            :aria-label="__('Quantity for {0}', [line.title])"
                            class="w-full"
                          />
                        </div>
                        <div>
                          <span class="mb-1 block text-xs text-ink-gray-6 sm:hidden">{{ __('Unit price') }}</span>
                          <TextInput
                            :model-value="rateDisplay(line)"
                            type="text"
                            inputmode="decimal"
                            :aria-label="__('Unit price for {0}', [line.title])"
                            class="w-full"
                            @focus="onRateFocus(line)"
                            @blur="onRateBlur(line)"
                            @update:model-value="(val) => onRateInput(line, val)"
                          >
                            <template #prefix>
                              <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
                            </template>
                          </TextInput>
                          <p
                            v-if="lineDiscountPercent(line) > 0"
                            class="mt-1 text-xs text-ink-green-7 tabular-nums"
                          >
                            {{ __('−{0}% off list', [lineDiscountPercent(line)]) }}
                          </p>
                        </div>
                        <div class="pb-1 text-end sm:pb-0">
                          <p class="text-base font-medium text-ink-gray-8 tabular-nums">
                            {{ moneyIn(Number(line.qty || 0) * Number(line.rate || 0), quote.currency) }}
                          </p>
                        </div>
                      </div>
                    </template>

                    <template v-else>
                      <div class="flex items-baseline justify-between gap-2 text-sm sm:contents">
                        <span class="text-ink-gray-6 tabular-nums sm:text-end">{{ line.qty }}</span>
                        <div class="text-ink-gray-6 tabular-nums sm:text-end">
                          <span>{{ moneyIn(line.rate, quote.currency) }}</span>
                          <p
                            v-if="lineDiscountPercent(line) > 0"
                            class="text-xs text-ink-gray-5 line-through"
                          >
                            {{ moneyIn(line.list_rate, quote.currency) }}
                          </p>
                        </div>
                        <p class="text-base font-medium text-ink-gray-8 tabular-nums sm:text-end">
                          {{ moneyIn(line.amount, quote.currency) }}
                        </p>
                      </div>
                    </template>
                  </div>
                </div>
              </div>

              <div class="space-y-1.5 border-t border-outline-gray-1 bg-surface-gray-1 px-4 py-3 text-sm">
                <div v-if="draftSavings > 0" class="flex items-center justify-between text-ink-green-7">
                  <span>{{ __('Negotiated discount') }}</span>
                  <span class="tabular-nums">{{ discountMoney(draftSavings, (n) => moneyIn(n, quote.currency)) }}</span>
                </div>
                <div v-if="quote.tax" class="flex items-center justify-between text-ink-gray-7">
                  <span>{{ __('Subtotal') }}</span>
                  <span class="tabular-nums">{{ moneyIn(quote.can_edit ? draftSubtotal : quote.subtotal, quote.currency) }}</span>
                </div>
                <div v-if="quote.tax" class="flex items-center justify-between text-ink-gray-7">
                  <span>{{ __('Tax') }}</span>
                  <span class="tabular-nums">{{ moneyIn(quote.tax, quote.currency) }}</span>
                </div>
                <div class="flex items-center justify-between text-base font-semibold text-ink-gray-9" :class="{ 'pt-1': quote.tax || draftSavings > 0 }">
                  <span>{{ __('Total') }}</span>
                  <span class="tabular-nums">{{ moneyIn(draftTotal, quote.currency) }}</span>
                </div>
              </div>
            </section>

            <section class="space-y-4 rounded-5 border border-outline-gray-1 p-4">
              <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Terms') }}</h2>
              <template v-if="quote.can_edit">
                <div class="grid gap-4 sm:grid-cols-2">
                  <div class="flex flex-col gap-1.5">
                    <span class="text-sm text-ink-gray-7">{{ __('Valid until') }}</span>
                    <DatePicker
                      v-model="validTill"
                      format="MMM D, YYYY"
                      :disabled="isBusy"
                    />
                  </div>
                  <label class="flex flex-col gap-1.5">
                    <span class="text-sm text-ink-gray-7">{{ __('Payment terms') }}</span>
                    <Select
                      v-model="paymentTerms"
                      :options="paymentTermsOptions"
                      :disabled="isBusy"
                    />
                  </label>
                </div>
                <label class="flex flex-col gap-1.5">
                  <span class="text-sm text-ink-gray-7">{{ __('Note to buyer') }}</span>
                  <Textarea
                    v-model="merchantNote"
                    :rows="3"
                    :disabled="isBusy"
                    :placeholder="__('Delivery lead time, bulk discount notes, or terms')"
                  />
                </label>
              </template>
              <dl v-else class="grid gap-4 text-sm sm:grid-cols-2">
                <div>
                  <dt class="text-ink-gray-6">{{ __('Valid until') }}</dt>
                  <dd class="mt-0.5 text-base text-ink-gray-9 tabular-nums">
                    {{ quote.valid_till ? longDate(quote.valid_till) : '—' }}
                  </dd>
                </div>
                <div>
                  <dt class="text-ink-gray-6">{{ __('Payment terms') }}</dt>
                  <dd class="mt-0.5 text-base text-ink-gray-9">
                    {{ quote.payment_terms || __('None') }}
                  </dd>
                </div>
                <div v-if="quote.merchant_note" class="sm:col-span-2">
                  <dt class="text-ink-gray-6">{{ __('Note to buyer') }}</dt>
                  <dd class="mt-1 whitespace-pre-line text-base text-ink-gray-8">{{ quote.merchant_note }}</dd>
                </div>
              </dl>
            </section>

            <!-- Below xl the right rail folds below the editor so items stay above the fold on mobile. -->
            <section v-if="!hasRail" class="rounded-5 border border-outline-gray-1">
              <QuoteRail :quote="quote" :draft-total="draftTotal" :has-terms="hasTerms" stacked />
            </section>
          </div>
        </PageBody>
      </ScrollArea>

      <aside v-if="hasRail" class="flex w-72 shrink-0 flex-col border-s border-outline-gray-1">
        <ScrollArea v-scroll-fade class="min-h-0 flex-1">
          <QuoteRail :quote="quote" :draft-total="draftTotal" :has-terms="hasTerms" />
        </ScrollArea>
      </aside>
    </div>

    <Dialog v-model:open="declineOpen" :title="__('Decline quote')" size="md">
      <div class="space-y-4">
        <p class="-mt-3 text-p-sm text-ink-gray-6">
          {{ __('Declining closes this request so the buyer can no longer accept it.') }}
        </p>
        <Textarea
          v-model="declineReason"
          :label="__('Reason (optional)')"
          :placeholder="__('Share why this request was declined')"
          :rows="3"
        />
      </div>
      <template #actions>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :label="__('Cancel')" @click="declineOpen = false" />
          <Button
            variant="solid"
            theme="red"
            :label="__('Decline quote')"
            :loading="declineAction.loading"
            @click="confirmDecline"
          />
        </div>
      </template>
    </Dialog>

    <Dialog v-model:open="leaveOpen" :title="__('Unsaved pricing changes')" size="sm">
      <p class="-mt-2 text-p-sm text-ink-gray-6">
        {{ __('Your edits to this quote have not been saved yet. Leave without saving?') }}
      </p>
      <template #actions>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :label="__('Stay')" @click="leaveOpen = false" />
          <Button variant="solid" theme="red" :label="__('Leave without saving')" @click="confirmLeave" />
        </div>
      </template>
    </Dialog>
  </template>

  <template v-else-if="quoteRequest.loading">
    <AppPageHeader :title="displayId" :back-to="listRoute('/quotes')" :breadcrumbs="breadcrumbs" />
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea class="min-w-0 flex-1">
        <PageBody width="narrow">
          <div class="space-y-6">
            <Skeleton class="h-24 w-full rounded-5" />
            <Skeleton class="h-56 w-full rounded-5" />
            <Skeleton class="h-44 w-full rounded-5" />
          </div>
        </PageBody>
      </ScrollArea>
      <aside v-if="hasRail" class="flex w-72 shrink-0 flex-col gap-4 border-s border-outline-gray-1 p-4">
        <Skeleton class="h-14 w-full rounded-4" />
        <Skeleton class="h-28 w-full rounded-4" />
        <Skeleton class="h-24 w-full rounded-4" />
      </aside>
    </div>
  </template>

  <template v-else>
    <AppPageHeader :title="displayId" :back-to="listRoute('/quotes')" :breadcrumbs="breadcrumbs" />
    <PageBody width="narrow">
      <EmptyState
        icon="lucide-triangle-alert"
        :title="__('Could not load this quote')"
        :description="quoteRequest.error ? errorMessage(quoteRequest.error) : __('This quote request could not be found.')"
      >
        <Button :label="__('Back to quotes')" variant="subtle" theme="gray" route="/quotes" />
      </EmptyState>
    </PageBody>
  </template>
</template>

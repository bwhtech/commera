<script setup>
import { computed, reactive, ref } from 'vue'
import { Alert, Button, Checkbox, Dialog, FormControl, Switch, TextInput, toast } from 'frappe-ui'
import { trySubmit, useMethodAction } from '../data/api'
import { errorMessage, isStaleWrite } from '../data/errors'
import { moneyIn, symbolFor } from '../data/format'
import { compactMaskedCode } from '../data/giftCards'
import {
  applyFullRefund,
  buildRefundPayload,
  canRefundAsGiftCard,
  computeRefundSummary,
  createRefundAllocation,
  returnedRefundableOf,
  setPurchasedGiftCardItemIncluded,
} from '../data/refundAllocation'
import { __ } from '../data/translation'

const props = defineProps({
  orderId: { type: String, required: true },
  status: { type: Object, default: () => ({}) },
})

// Keep the reviewed tender balances fixed for this opening of the dialog.
const status = props.status
const money = (amount) => moneyIn(amount, status.currency, status.precision)
const currencySymbol = computed(() => symbolFor(status.currency))

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['refresh'])

const allocation = reactive(createRefundAllocation(status))
const summary = computed(() => computeRefundSummary(allocation, status))
const giftCards = computed(() => status.gift_cards ?? [])
const purchasedGiftCards = computed(() => status.purchased_gift_cards ?? [])
const showTenderInputs = computed(() => summary.value.hasGiftCardTenders || summary.value.hasPurchasedGiftCards)
const returnedRefundable = returnedRefundableOf(status)
const offerGiftCardRefund = canRefundAsGiftCard(status)

function isPurchasedItemSelected(salesOrderItem) {
  return (allocation.selectedPurchasedGiftCardItems ?? []).includes(salesOrderItem)
}

function togglePurchasedItem(salesOrderItem, checked) {
  setPurchasedGiftCardItemIncluded(allocation, status, salesOrderItem, Boolean(checked))
}

const refundAsGiftCard = computed({
  get: () => allocation.mode === 'gift_card',
  set: (enabled) => {
    allocation.mode = enabled ? 'gift_card' : 'tenders'
  },
})

const refundAction = useMethodAction('commera.api.admin.refunds.create_order_refund', { quiet: true })
// Block double clicks even before the request enters its loading state.
const refunding = ref(false)
const submitError = ref('')
const submitStale = ref(false)

function fillMaximum() {
  applyFullRefund(allocation, status)
}

function buildSuccessToast(result) {
  const refundedTotal = result?.total_refunded ?? summary.value.plannedTotal
  if (result?.issued_gift_card) {
    return {
      title: __('Refunded {0} as a new gift card', [money(refundedTotal)]),
      description: __('Issued gift card {0}.', [result.issued_gift_card.masked_code || result.issued_gift_card.name]),
    }
  }
  const parts = []
  if (result?.gateway_payment_entry) {
    parts.push(__('Reference {0}', [result.gateway_payment_entry]))
  }
  for (const gcRefund of result?.gift_card_refunds ?? []) {
    parts.push(__('{0} to {1}', [money(gcRefund.amount), gcRefund.masked_code || gcRefund.gift_card]))
  }
  if (!parts.length && result?.payment_entry) {
    parts.push(__('Reference {0}', [result.payment_entry]))
  }
  const isManualOnly = summary.value.manualRefundAmount > 0 && summary.value.giftCardsTotal === 0
  return {
    title: isManualOnly
      ? __('Recorded {0} refund', [money(refundedTotal)])
      : __('Refund submitted for {0}', [money(refundedTotal)]),
    description: parts.join(' · '),
  }
}

async function refund() {
  if (refunding.value || !status.version || !summary.value.valid) return
  refunding.value = true
  submitError.value = ''
  submitStale.value = false
  try {
    const payload = buildRefundPayload(props.orderId, allocation, status)
    const refunded = await trySubmit(refundAction, payload)
    if (!refunded) {
      submitError.value = errorMessage(refundAction.error, __('Could not complete this refund. Try again.'))
      submitStale.value = isStaleWrite(refundAction.error) || /changed/i.test(submitError.value)
      return
    }
    const result = refundAction.data
    if (!result) return

    open.value = false
    const message = buildSuccessToast(result)
    toast.success(message.title, message.description ? { description: message.description } : undefined)
    emit('refresh')
  } finally {
    refunding.value = false
  }
}

function reloadRefundStatus() {
  open.value = false
  emit('refresh')
}

const confirmLabel = computed(() => {
  const total = money(summary.value.plannedTotal)
  if (refundAsGiftCard.value) {
    return __('Issue {0} gift card', [total])
  }
  if (summary.value.manualRefundAmount > 0 && summary.value.giftCardsTotal === 0) {
    return __('Record {0} refund', [total])
  }
  if (summary.value.manualRefundAmount > 0 && summary.value.giftCardsTotal > 0) {
    return __('Record & credit {0}', [total])
  }
  return __('Refund {0}', [total])
})
</script>

<template>
  <Dialog v-model:open="open" :title="__('Refund this order')" size="md" :dismissible="!refunding">
    <template #default>
      <div class="space-y-4">
        <Alert
          v-if="submitError"
          theme="red"
          :title="__('Refund could not be completed')"
          :description="submitError"
          :primary-action="submitStale ? { label: __('Reload order status'), onClick: reloadRefundStatus } : undefined"
        />
        <FormControl
          v-if="!refundAsGiftCard && !showTenderInputs"
          v-model="allocation.gatewayAmount"
          type="number"
          min="0.01"
          :max="summary.tenderCap"
          step="0.01"
          :label="__('Refund amount')"
          :description="__('Up to {0} refundable on this order.', [money(summary.tenderCap)])"
          :error="summary.errors.gateway || summary.errors.total"
          :disabled="refunding"
        />

        <p v-if="!refundAsGiftCard && summary.manualRefundAmount === 0 && summary.plannedTotal > 0" class="text-p-base text-ink-gray-7">
          {{
            showTenderInputs
              ? __('Sends {0} back to the selected payment methods on {1}. Stock does not change, and this cannot be undone from here.', [money(summary.plannedTotal), orderId])
              : __('{0} goes back to the customer on {1} via their original payment method. Stock does not change, and this cannot be undone from here.', [money(summary.plannedTotal), orderId])
          }}
        </p>
        <p v-else-if="summary.manualRefundAmount > 0" class="text-p-base text-ink-gray-7">
          {{
            summary.giftCardsTotal > 0
              ? __('Only record this after returning {0} to the customer for {1}. This action does not send that money. Only the gift card part is credited automatically.', [money(summary.manualRefundAmount), orderId])
              : __('Only record this after returning {0} to the customer for {1}. This action does not send money or change stock.', [money(summary.manualRefundAmount), orderId])
          }}
        </p>

        <div v-if="summary.hasPurchasedGiftCards" class="space-y-2.5 rounded-5 border border-outline-gray-1 p-3.5">
          <div>
            <p class="text-sm font-medium text-ink-gray-8">{{ __('Purchased gift cards in this order') }}</p>
            <p class="text-xs text-ink-gray-5">
              {{
                status.is_mixed_order
                  ? __('Choose whether to disable and reverse purchased gift cards, or leave them unchecked to refund only physical items.')
                  : __('Select the purchased gift cards to disable and refund.')
              }}
            </p>
          </div>
          <div class="space-y-2">
            <div
              v-for="item in purchasedGiftCards"
              :key="item.sales_order_item"
              class="flex items-start justify-between gap-3 rounded-4 bg-surface-gray-1 px-3 py-2 text-sm"
            >
              <Checkbox
                :model-value="isPurchasedItemSelected(item.sales_order_item)"
                :disabled="refunding || item.is_used"
                :label="item.title"
                @update:model-value="togglePurchasedItem(item.sales_order_item, $event)"
              />
              <div class="shrink-0 text-end">
                <p class="font-medium tabular-nums text-ink-gray-9">{{ money(item.amount) }}</p>
                <p v-if="item.is_used" class="text-xs text-ink-amber-8">
                  {{ __('Already used') }}
                </p>
                <p v-else-if="item.cards?.length" class="font-mono text-xs text-ink-gray-5" dir="ltr">
                  {{ item.cards.map(compactMaskedCode).join(', ') }}
                </p>
              </div>
            </div>
          </div>
          <Alert
            v-if="summary.giftCardCodesToDisable.length"
            theme="amber"
            :title="__('This refund permanently disables these gift cards')"
          >
            <template #description>
              <span class="font-mono" dir="ltr">{{ summary.giftCardCodesToDisable.join(', ') }}</span>
              <span class="block">{{ __('Their balances drop to zero, and the codes stop working. This cannot be undone.') }}</span>
            </template>
          </Alert>
        </div>

        <div
          v-if="offerGiftCardRefund"
          class="flex items-center justify-between gap-3 rounded-5 border border-outline-gray-1 px-3.5 py-3"
        >
          <div class="min-w-0">
            <p class="text-sm font-medium text-ink-gray-8">{{ __('Refund as new gift card') }}</p>
            <p class="text-xs text-ink-gray-5">
              {{ __('Issues a new active gift card and emails the code to the customer instead of refunding the original payment method. Stock does not change, and this cannot be undone from here.') }}
            </p>
          </div>
          <Switch
            size="sm"
            :aria-label="__('Refund as new gift card')"
            v-model="refundAsGiftCard"
            :disabled="refunding"
          />
        </div>

        <div v-if="refundAsGiftCard" class="space-y-3 rounded-5 border border-outline-gray-1 bg-surface-gray-1 p-3.5">
          <FormControl
            v-model="allocation.giftCardRefundAmount"
            type="number"
            min="0.01"
            :max="summary.effectiveCap"
            step="0.01"
            :label="__('Gift card refund amount')"
            :description="__('Up to {0} refundable on this order.', [money(summary.effectiveCap)])"
            :error="summary.errors.giftCardRefund"
            :disabled="refunding"
          />
        </div>

        <div v-else-if="showTenderInputs" class="space-y-3 rounded-5 border border-outline-gray-1 p-3.5">
          <div class="flex items-center justify-between gap-2">
            <p class="text-sm font-medium text-ink-gray-8">{{ __('Refund allocation by tender') }}</p>
            <Button
              variant="ghost"
              size="sm"
              :label="__('Fill max')"
              :disabled="refunding"
              @click="fillMaximum"
            />
          </div>

          <div v-if="summary.hasGatewayTender" class="space-y-1">
            <div class="flex items-baseline justify-between gap-2 text-xs">
              <label for="refund-gateway-amount" class="font-medium text-ink-gray-7">
                {{ status.manual ? __('Original payment (manual)') : __('Original payment method') }}
              </label>
              <span class="tabular-nums text-ink-gray-5">
                {{ __('Up to {0}', [money(summary.gatewayCap)]) }}
              </span>
            </div>
            <TextInput
              id="refund-gateway-amount"
              v-model="allocation.gatewayAmount"
              type="number"
              min="0"
              :max="summary.gatewayCap"
              step="0.01"
              :disabled="refunding"
            >
              <template v-if="currencySymbol" #prefix>
                <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
              </template>
            </TextInput>
            <p v-if="summary.errors.gateway" class="text-xs text-ink-red-7">{{ summary.errors.gateway }}</p>
          </div>

          <div v-for="card in giftCards" :key="card.gift_card" class="space-y-1">
            <div class="flex items-baseline justify-between gap-2 text-xs">
              <label :for="`refund-gc-${card.gift_card}`" class="font-medium text-ink-gray-7">
                {{ __('Gift card') }} <span class="font-mono" dir="ltr">{{ card.masked_code }}</span>
              </label>
              <span class="tabular-nums text-ink-gray-5">
                {{
                  Number(card.refundable || 0) > 0
                    ? __('Up to {0}', [money(card.refundable)])
                    : card.is_expired
                      ? __('Expired')
                      : __('Unavailable for refund')
                }}
              </span>
            </div>
            <TextInput
              :id="`refund-gc-${card.gift_card}`"
              v-model="allocation.giftCardAmounts[card.gift_card]"
              type="number"
              min="0"
              :max="card.refundable"
              step="0.01"
              :disabled="refunding || Number(card.refundable || 0) <= 0"
            >
              <template v-if="currencySymbol" #prefix>
                <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
              </template>
            </TextInput>
            <p v-if="summary.errors.giftCards[card.gift_card]" class="text-xs text-ink-red-7">
              {{ summary.errors.giftCards[card.gift_card] }}
            </p>
          </div>

          <div class="flex items-center justify-between border-t border-outline-gray-1 pt-2.5 text-sm">
            <span class="text-ink-gray-6">{{ __('Total to refund') }}</span>
            <span class="font-semibold tabular-nums text-ink-gray-9">
              {{ money(summary.plannedTotal) }}
              <span class="font-normal text-ink-gray-5">/ {{ money(summary.tenderCap) }}</span>
            </span>
          </div>

          <Alert
            v-if="summary.reissueOnlyAmount > 0 && summary.tenderCap > 0"
            theme="amber"
            :title="__('{0} of this order was paid with a gift card that has expired. Refund that part as a new gift card.', [money(summary.reissueOnlyAmount)])"
          />

          <!-- Opening with nothing selected is a next step, not a mistake. -->
          <Alert
            v-if="summary.errors.total"
            :theme="summary.effectiveCap > 0 ? 'red' : 'gray'"
            :title="summary.errors.total"
          />
        </div>

        <p v-if="returnedRefundable" class="text-p-sm text-ink-gray-5">
          {{ __('{0} of returned items is not refunded yet.', [money(returnedRefundable)]) }}
        </p>

        <p v-if="status.amount_refunded" class="text-p-sm text-ink-gray-5">
          {{ __('{0} has already been refunded on this order.', [money(status.amount_refunded)]) }}
        </p>

        <p v-if="status.only_charges" class="text-p-sm text-ink-gray-5">
          {{ __('The goods are already fully refunded. Only shipping and other charges are left.') }}
        </p>
      </div>
    </template>

    <template #actions>
      <!-- Stacked on a phone, side by side from sm up; the money-moving button is
           never the one under a stray thumb at the top. -->
      <div class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button class="w-full sm:w-auto" :label="__('Keep the payment')" :disabled="refunding" @click="open = false" />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          :theme="refundAsGiftCard ? 'gray' : 'red'"
          :label="confirmLabel"
          :loading="refunding"
          :disabled="refunding || !status.version || !summary.valid"
          @click="refund"
        />
      </div>
    </template>
  </Dialog>
</template>

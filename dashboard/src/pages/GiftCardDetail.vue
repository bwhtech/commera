<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  Alert,
  Badge,
  Breadcrumbs,
  Button,
  Checkbox,
  DatePicker,
  Dialog,
  Dropdown,
  FormControl,
  ScrollArea,
  Skeleton,
  Textarea,
  toast,
} from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PageBody from '../components/PageBody.vue'
import RecordActivity from '../components/RecordActivity.vue'
import StatusBadge from '../components/StatusBadge.vue'
import GiftCardRail from '../components/gift_cards/GiftCardRail.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { erpnextLink } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { discountMoney, longDate, moneyIn, shortDate, shortDateTime } from '../data/format'
import {
  balanceBarWidthClass,
  balancePercent,
  buildRecipientUpdatePayload,
  canEditRecipient,
  canRecognizeCardBreakage,
  canResendToCustomer,
  canResendToRecipient,
  compactMaskedCode,
  giftCardStatusKey,
  sourceLabel,
  transactionTypeLabel,
} from '../data/giftCards'
import { __ } from '../data/translation'
import { orderRoute } from '../ia/routes'
import { useIsMobile } from '../utils/useIsMobile'
import { listRoute } from '../utils/useListQuery'
import { usePageQuery } from '../utils/pageWidth'

const route = useRoute()
const isMobile = useIsMobile()
const hasRail = usePageQuery('(min-width: 1280px)')

const cardRequest = useAdminRead('gift_cards.get_gift_card', {
  params: () => ({ name: route.params.id }),
  refetch: true,
})
const card = computed(() => cardRequest.data)

const updateAction = useAdminAction('gift_cards.update_gift_card')
const resendAction = useAdminAction('gift_cards.resend_notification')
const disableAction = useAdminAction('gift_cards.disable_gift_card')

const editingRecipient = ref(false)
const recipientExpanded = ref(false)
const recipientDraft = reactive({
  name: '',
  email: '',
  message: '',
  sendOn: '',
})
const recipientEmailError = ref('')

// Permanent disable confirmation dialog (opened from header overflow menu).
const disableDialogOpen = ref(false)
const disableReason = ref('')
const recognizeBreakage = ref(false)

watch(
  () => route.params.id,
  () => {
    editingRecipient.value = false
    recipientExpanded.value = false
    recipientEmailError.value = ''
    disableDialogOpen.value = false
  },
)

function openDisableDialog() {
  disableReason.value = ''
  recognizeBreakage.value = false
  disableDialogOpen.value = true
}

async function confirmDisable() {
  const ok = await trySubmit(disableAction, {
    name: card.value.name,
    reason: disableReason.value.trim() || undefined,
    recognize_breakage: recognizeBreakage.value ? 1 : 0,
  })
  if (!ok) return
  disableDialogOpen.value = false
  toast.success(__('Gift card disabled permanently'))
  await cardRequest.reload()
}

function startEditRecipient() {
  if (!card.value) return
  recipientDraft.name = card.value.recipient_name || ''
  recipientDraft.email = card.value.recipient_email || ''
  recipientDraft.message = card.value.recipient_message || ''
  recipientDraft.sendOn = card.value.send_on || ''
  recipientEmailError.value = ''
  recipientExpanded.value = true
  editingRecipient.value = true
}

function toggleRecipientDetails() {
  if (editingRecipient.value) return
  recipientExpanded.value = !recipientExpanded.value
}

async function saveRecipient() {
  const email = recipientDraft.email.trim()
  if (email && !email.includes('@')) {
    recipientEmailError.value = __('Enter a valid recipient email address.')
    return
  }
  recipientEmailError.value = ''
  const payload = buildRecipientUpdatePayload(
    card.value.name,
    recipientDraft,
    new Date().getTimezoneOffset(),
  )
  const ok = await trySubmit(updateAction, payload)
  if (!ok) return
  editingRecipient.value = false
  toast.success(__('Recipient details updated'))
  await cardRequest.reload()
}

const resendingTarget = ref(null)
async function resend(target) {
  if (resendingTarget.value) return
  resendingTarget.value = target
  try {
    const ok = await trySubmit(resendAction, { name: card.value.name, target })
    if (!ok) return
    toast.success(
      target === 'recipient'
        ? __('Gift card email resent to recipient')
        : __('Gift card email resent to customer'),
    )
    await cardRequest.reload()
  } finally {
    resendingTarget.value = null
  }
}

const displayCode = computed(() => compactMaskedCode(card.value) || route.params.id)

const breadcrumbs = computed(() =>
  isMobile.value
    ? [{ label: displayCode.value }]
    : [
        { label: __('Gift cards'), route: listRoute('/gift-cards') },
        { label: displayCode.value },
      ],
)

const moreActions = computed(() => {
  const groups = [
    {
      group: 'ERPNext',
      hideLabel: true,
      options: [
        {
          label: __('Open in ERPNext'),
          icon: 'lucide-external-link',
          onClick: () => window.open(erpnextLink('Commera Gift Card', card.value.name), '_blank', 'noopener'),
        },
      ],
    },
  ]
  if (card.value && card.value.status !== 'Disabled') {
    groups.push({
      group: __('Danger'),
      hideLabel: true,
      options: [
        {
          label: __('Disable permanently'),
          icon: 'lucide-ban',
          theme: 'red',
          onClick: openDisableDialog,
        },
      ],
    })
  }
  return groups
})

const hasCardActions = computed(() => {
  if (!card.value) return false
  const canAdjust = card.value.status !== 'Disabled' && card.value.status !== 'Expired'
  const canToggleFreeze = card.value.status === 'Active' || card.value.status === 'Frozen'
  return canAdjust || canToggleFreeze || canRecognizeCardBreakage(card.value)
})

const hasRecipientInfo = computed(() =>
  Boolean(
    card.value?.send_to_recipient ||
      card.value?.recipient_email ||
      card.value?.recipient_name ||
      card.value?.recipient_message,
  ),
)

const resolvedDeliveryStatus = computed(() => {
  if (!card.value) return 'created'
  if (card.value.delivery_status) return card.value.delivery_status
  if (card.value.status === 'Scheduled') return 'scheduled'
  if (card.value.notification_sent_at) return 'sent'
  if (card.value.send_on) return 'scheduled'
  return 'created'
})

const deliveryBadge = computed(() => {
  const status = resolvedDeliveryStatus.value
  if (status === 'queued') return { label: __('Sending shortly'), theme: 'amber' }
  if (status === 'resend_failed') return { label: __('Resend failed'), theme: 'red' }
  if (status === 'failed') return { label: __('Delivery failed'), theme: 'red' }
  if (status === 'sent') return { label: __('Sent'), theme: 'green' }
  if (status === 'scheduled') return { label: __('Scheduled'), theme: 'blue' }
  return { label: __('Not sent'), theme: 'gray' }
})

const quickResendTarget = computed(() => {
  if (canResendToRecipient(card.value)) return 'recipient'
  if (canResendToCustomer(card.value)) return 'customer'
  return null
})

const mobileHeaderShowsEdit = computed(() =>
  Boolean(
    resolvedDeliveryStatus.value === 'failed' &&
      canEditRecipient(card.value) &&
      !editingRecipient.value,
  ),
)

const recipientSummaryLine = computed(() => {
  if (!card.value) return ''
  if (hasRecipientInfo.value) {
    if (card.value.recipient_name && card.value.recipient_email) {
      return `${card.value.recipient_name} · ${card.value.recipient_email}`
    }
    if (card.value.recipient_name || card.value.recipient_email) {
      return card.value.recipient_name || card.value.recipient_email
    }
    return card.value.send_on
      ? __('Scheduled for {0}', [longDate(card.value.send_on)])
      : __('Not sent yet')
  }
  if (card.value.purchaser_email) return card.value.purchaser_email
  if (card.value.customer_name || card.value.customer) {
    return card.value.customer_name || card.value.customer
  }
  return __('No separate recipient configured.')
})

const transactions = computed(() => card.value?.transactions ?? [])

function formatSignedAmount(tx) {
  const amount = Number(tx.amount) || 0
  const formatted = moneyIn(Math.abs(amount), tx.currency || card.value?.currency)
  if (amount > 0) return `+${formatted}`
  if (amount < 0) return discountMoney(Math.abs(amount), (value) => moneyIn(value, tx.currency || card.value?.currency))
  return formatted
}

const canRetryLoad = computed(() => {
  const type = cardRequest.error?.type
  return Boolean(cardRequest.error) && type !== 'PermissionError' && type !== 'DoesNotExistError'
})

const loadFailure = computed(() =>
  cardRequest.error
    ? {
        icon: 'lucide-triangle-alert',
        title: __('Could not load this gift card'),
        description: errorMessage(cardRequest.error),
      }
    : {
        icon: 'lucide-search-x',
        title: __('Gift card not found'),
        description: __('No gift card matches {0}.', [route.params.id]),
      },
)
</script>

<template>
  <template v-if="card">
    <AppPageHeader :title="displayCode" :back-to="listRoute('/gift-cards')">
      <template #title>
        <div class="flex min-w-0 items-center gap-2 overflow-hidden">
          <Breadcrumbs class="min-w-0 tabular-nums" :items="breadcrumbs" />
          <StatusBadge class="shrink-0" :status="giftCardStatusKey(card.status)" />
        </div>
      </template>
      <template #actions>
        <Dropdown :options="moreActions" align="end">
          <Button icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
      </template>
    </AppPageHeader>

    <!-- Two panes, each with its own scroll: balance, recipient, ledger, and activity on the left;
         adjustments, lifecycle, customer, and metadata in the right rail from xl. -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <!-- min-w-0 prevents the flex-1 scroll pane from overflowing its parent shell. -->
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <div class="mx-auto max-w-[56rem] space-y-4 px-3 pb-16 pt-4 sm:space-y-6 sm:px-5 sm:pt-5">
          <section class="rounded-5 border border-outline-gray-1 bg-surface-base p-4 text-start">
            <p class="text-xs font-medium text-ink-gray-6">{{ __('Balance') }}</p>
            <div class="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <p class="text-3xl font-semibold tabular-nums text-ink-gray-9">
                {{ moneyIn(card.balance, card.currency) }}
              </p>
              <p
                v-if="Number(card.balance) < Number(card.initial_value)"
                class="text-sm tabular-nums text-ink-gray-5"
              >
                {{ __('of {0}', [moneyIn(card.initial_value, card.currency)]) }}
              </p>
            </div>

            <div
              class="mt-3 h-1 w-full overflow-hidden rounded-full bg-surface-gray-3"
              role="meter"
              :aria-label="__('Remaining balance')"
              aria-valuemin="0"
              :aria-valuemax="100"
              :aria-valuenow="balancePercent(card.balance, card.initial_value)"
            >
              <div
                class="h-full rounded-full bg-surface-gray-10"
                :class="balanceBarWidthClass(card.balance, card.initial_value)"
              />
            </div>

            <p class="mt-3 text-sm tabular-nums text-ink-gray-5">
              {{ card.name }} · {{ sourceLabel(card.source) }} · {{ __('Issued {0}', [shortDate(card.creation)]) }}
            </p>

            <div v-if="Number(card.reserved_amount || 0) > 0" class="mt-4">
              <Alert
                theme="amber"
                :title="__('{0} currently reserved in checkout', [moneyIn(card.reserved_amount, card.currency)])"
                :description="__('Available balance ready to spend: {0}. Holds release automatically if checkout does not complete.', [moneyIn(card.available_balance, card.currency)])"
              />
            </div>

            <div v-if="card.status === 'Frozen'" class="mt-4">
              <Alert
                theme="amber"
                :title="__('Gift card is frozen')"
                :description="
                  card.status_reason
                    ? __('Reason: {0}. Frozen on {1}.', [card.status_reason, shortDateTime(card.frozen_at)])
                    : __('Frozen on {0}. Unfreeze to resume redemptions.', [shortDateTime(card.frozen_at)])
                "
              />
            </div>

            <div v-else-if="card.status === 'Disabled'" class="mt-4">
              <Alert
                theme="red"
                :title="__('Gift card is permanently disabled')"
                :description="
                  card.status_reason
                    ? __('Reason: {0}. Disabled on {1}.', [card.status_reason, shortDateTime(card.disabled_at)])
                    : __('Disabled on {0}.', [shortDateTime(card.disabled_at)])
                "
              />
            </div>
          </section>

          <section v-if="!hasRail && hasCardActions" class="rounded-5 border border-outline-gray-1 bg-surface-base">
            <GiftCardRail :card="card" part="actions" stacked @updated="cardRequest.reload()" />
          </section>

          <section class="rounded-5 border border-outline-gray-1 bg-surface-base" :class="hasRail ? 'p-4' : ''">
            <div v-if="hasRail" class="flex flex-wrap items-center justify-between gap-2">
              <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Recipient and delivery') }}</h2>
              <div class="flex flex-wrap items-center gap-2">
                <Button
                  v-if="canEditRecipient(card) && !editingRecipient"
                  variant="ghost"
                  size="sm"
                  icon-left="lucide-pencil"
                  :label="hasRecipientInfo ? __('Edit recipient') : __('Add recipient')"
                  @click="startEditRecipient"
                />
                <Button
                  v-if="canResendToRecipient(card) && !editingRecipient"
                  variant="subtle"
                  theme="gray"
                  size="sm"
                  icon-left="lucide-mail"
                  :label="__('Resend to recipient')"
                  :loading="resendingTarget === 'recipient'"
                  :disabled="Boolean(resendingTarget)"
                  @click="resend('recipient')"
                />
                <Button
                  v-if="canResendToCustomer(card) && !editingRecipient"
                  variant="subtle"
                  theme="gray"
                  size="sm"
                  icon-left="lucide-send"
                  :label="__('Resend to customer')"
                  :loading="resendingTarget === 'customer'"
                  :disabled="Boolean(resendingTarget)"
                  @click="resend('customer')"
                />
              </div>
            </div>

            <div v-else class="flex items-center gap-2 px-4 py-3">
              <button
                type="button"
                class="flex min-w-0 flex-1 select-none touch-manipulation items-center gap-2 text-start transition-opacity duration-150 active:opacity-75"
                :aria-expanded="recipientExpanded || editingRecipient"
                aria-controls="gift-card-recipient-details"
                @click="toggleRecipientDetails"
              >
                <span
                  class="lucide-chevron-down size-4 shrink-0 text-ink-gray-5 transition-transform duration-150 ease-out"
                  :class="{ 'rotate-180': recipientExpanded || editingRecipient }"
                  aria-hidden="true"
                />
                <div class="min-w-0 flex-1">
                  <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <h2 class="text-sm font-semibold text-ink-gray-8">{{ __('Recipient and delivery') }}</h2>
                    <Badge
                      size="sm"
                      variant="subtle"
                      :theme="deliveryBadge.theme"
                      :label="deliveryBadge.label"
                    />
                  </div>
                  <p class="mt-0.5 truncate text-xs text-ink-gray-5" dir="auto">
                    {{ recipientSummaryLine }}
                  </p>
                </div>
              </button>
              <Button
                v-if="mobileHeaderShowsEdit"
                class="shrink-0"
                variant="subtle"
                theme="gray"
                size="sm"
                icon-left="lucide-pencil"
                :label="__('Edit recipient')"
                @click="startEditRecipient"
              />
              <Button
                v-else-if="quickResendTarget && !editingRecipient"
                class="shrink-0"
                variant="subtle"
                theme="gray"
                size="sm"
                icon-left="lucide-mail"
                :label="__('Resend')"
                :loading="resendingTarget === quickResendTarget"
                :disabled="Boolean(resendingTarget)"
                @click="resend(quickResendTarget)"
              />
            </div>

            <div
              v-if="hasRail || recipientExpanded || editingRecipient"
              id="gift-card-recipient-details"
              :class="hasRail ? '' : 'border-t border-outline-gray-1 px-4 pb-4 pt-3'"
            >
              <form v-if="editingRecipient" :class="hasRail ? 'mt-4 space-y-3' : 'space-y-3'" @submit.prevent="saveRecipient">
                <div class="grid gap-3 sm:grid-cols-[repeat(2,minmax(0,1fr))]">
                  <div class="min-w-0">
                    <FormControl
                      v-model="recipientDraft.email"
                      type="email"
                      :label="__('Recipient email')"
                      :placeholder="__('recipient@example.com')"
                      :error="recipientEmailError"
                    />
                  </div>
                  <div class="min-w-0">
                    <FormControl
                      v-model="recipientDraft.name"
                      type="text"
                      :label="__('Recipient name')"
                    />
                  </div>
                </div>
                <Textarea
                  v-model="recipientDraft.message"
                  :rows="2"
                  :label="__('Personal message')"
                />
                <div class="sm:w-56">
                  <DatePicker v-model="recipientDraft.sendOn" :label="__('Scheduled send date')" />
                </div>
                <div class="flex justify-end gap-2">
                  <Button
                    variant="ghost"
                    theme="gray"
                    size="sm"
                    :label="__('Cancel')"
                    :disabled="updateAction.loading"
                    @click="editingRecipient = false"
                  />
                  <Button
                    variant="solid"
                    theme="gray"
                    size="sm"
                    type="submit"
                    :label="__('Apply')"
                    :loading="updateAction.loading"
                  />
                </div>
              </form>

              <div v-else :class="hasRail ? 'mt-3' : 'space-y-3'">
                <dl v-if="hasRecipientInfo" class="grid gap-3 text-sm sm:grid-cols-2">
                  <div>
                    <dt class="text-ink-gray-5">{{ __('Recipient') }}</dt>
                    <dd class="mt-0.5 text-ink-gray-9">{{ card.recipient_name || '—' }}</dd>
                  </div>
                  <div>
                    <dt class="text-ink-gray-5">{{ __('Email') }}</dt>
                    <dd class="mt-0.5 break-all text-ink-gray-9">{{ card.recipient_email || '—' }}</dd>
                  </div>
                  <div>
                    <dt class="text-ink-gray-5">{{ __('Delivery status') }}</dt>
                    <dd class="mt-0.5 text-ink-gray-8">
                      <template v-if="resolvedDeliveryStatus === 'queued'">
                        {{ __('Sending shortly') }}
                      </template>
                      <template v-else-if="resolvedDeliveryStatus === 'resend_failed'">
                        <span class="text-ink-red-7">
                          {{
                            card.notification_delivered_at
                              ? __('Sent {0}. Latest resend failed. Use Resend to try again.', [shortDateTime(card.notification_delivered_at)])
                              : __('Previously sent. Latest resend failed. Use Resend to try again.')
                          }}
                        </span>
                      </template>
                      <template v-else-if="resolvedDeliveryStatus === 'failed'">
                        <span class="text-ink-red-7">
                          {{
                            canEditRecipient(card)
                              ? __('Delivery failed. Edit the recipient email if needed, then resend.')
                              : __('Delivery failed. Use Resend to try again.')
                          }}
                        </span>
                      </template>
                      <template v-else-if="resolvedDeliveryStatus === 'sent' && card.notification_sent_at">
                        {{ __('Sent {0}', [shortDateTime(card.notification_sent_at)]) }}
                      </template>
                      <template v-else-if="resolvedDeliveryStatus === 'sent'">
                        {{ __('Sent') }}
                      </template>
                      <template v-else-if="card.send_on">
                        {{ __('Scheduled for {0}', [longDate(card.send_on)]) }}
                      </template>
                      <template v-else>{{ __('Not sent yet') }}</template>
                    </dd>
                  </div>
                  <div v-if="!hasRail && card.sales_order">
                    <dt class="text-ink-gray-5">{{ __('Origin order') }}</dt>
                    <dd class="mt-0.5">
                      <router-link
                        :to="orderRoute(card.sales_order)"
                        class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
                      >
                        <span>{{ card.sales_order }}</span>
                        <span class="lucide-arrow-right size-3.5 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
                      </router-link>
                    </dd>
                  </div>
                  <div v-if="card.recipient_message" class="sm:col-span-2">
                    <dt class="text-ink-gray-5">{{ __('Personal message') }}</dt>
                    <dd class="mt-0.5 whitespace-pre-line text-p-sm text-ink-gray-8">
                      {{ card.recipient_message }}
                    </dd>
                  </div>
                </dl>
                <div v-else class="space-y-2 text-sm">
                  <p :class="['failed', 'resend_failed'].includes(resolvedDeliveryStatus) ? 'text-ink-red-7' : 'text-ink-gray-5'">
                    {{
                      resolvedDeliveryStatus === 'queued'
                        ? __('Sending to customer shortly.')
                        : resolvedDeliveryStatus === 'resend_failed'
                          ? (card.notification_delivered_at
                              ? __('Sent to customer on {0}. Latest resend failed. Use Resend to try again.', [shortDateTime(card.notification_delivered_at)])
                              : __('Previously sent to customer. Latest resend failed. Use Resend to try again.'))
                          : resolvedDeliveryStatus === 'failed'
                            ? __('Customer email failed. Use Resend to try again.')
                            : resolvedDeliveryStatus === 'sent' && card.notification_sent_at
                              ? __('Delivered to customer on {0}.', [shortDateTime(card.notification_sent_at)])
                              : __('No separate recipient configured.')
                    }}
                  </p>
                  <div v-if="!hasRail && card.sales_order" class="flex items-center justify-between gap-2">
                    <span class="text-ink-gray-5">{{ __('Origin order') }}</span>
                    <router-link
                      :to="orderRoute(card.sales_order)"
                      class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
                    >
                      <span>{{ card.sales_order }}</span>
                      <span class="lucide-arrow-right size-3.5 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
                    </router-link>
                  </div>
                </div>

                <div
                  v-if="
                    !hasRail &&
                    (canEditRecipient(card) ||
                      (mobileHeaderShowsEdit && quickResendTarget) ||
                      (canResendToRecipient(card) && canResendToCustomer(card)))
                  "
                  class="flex flex-wrap items-center gap-2 pt-1"
                >
                  <Button
                    v-if="canEditRecipient(card) && !mobileHeaderShowsEdit"
                    variant="subtle"
                    theme="gray"
                    size="sm"
                    icon-left="lucide-pencil"
                    :label="hasRecipientInfo ? __('Edit recipient') : __('Add recipient')"
                    @click="startEditRecipient"
                  />
                  <Button
                    v-if="mobileHeaderShowsEdit && canResendToRecipient(card)"
                    variant="subtle"
                    theme="gray"
                    size="sm"
                    icon-left="lucide-mail"
                    :label="__('Resend to recipient')"
                    :loading="resendingTarget === 'recipient'"
                    :disabled="Boolean(resendingTarget)"
                    @click="resend('recipient')"
                  />
                  <Button
                    v-if="canResendToCustomer(card) && (mobileHeaderShowsEdit || canResendToRecipient(card))"
                    variant="subtle"
                    theme="gray"
                    size="sm"
                    icon-left="lucide-send"
                    :label="__('Resend to customer')"
                    :loading="resendingTarget === 'customer'"
                    :disabled="Boolean(resendingTarget)"
                    @click="resend('customer')"
                  />
                </div>
              </div>
            </div>
          </section>

          <section class="overflow-hidden rounded-5 border border-outline-gray-1 bg-surface-base">
            <header class="flex items-center justify-between gap-2 border-b border-outline-gray-1 px-4 py-3">
              <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Transactions') }}</h2>
              <span class="text-sm tabular-nums text-ink-gray-5">
                {{ transactions.length === 1 ? __('1 entry') : __('{0} entries', [transactions.length]) }}
              </span>
            </header>

            <template v-if="transactions.length">
              <ul class="divide-y divide-outline-gray-1 sm:hidden">
                <li v-for="tx in transactions" :key="tx.name" class="space-y-1 px-4 py-3 text-sm">
                  <div class="flex items-baseline justify-between gap-3">
                    <p class="font-medium text-ink-gray-8">{{ transactionTypeLabel(tx.transaction_type) }}</p>
                    <p
                      class="shrink-0 font-medium tabular-nums"
                      :class="Number(tx.amount) > 0 ? 'text-ink-green-6' : Number(tx.amount) < 0 ? 'text-ink-red-6' : 'text-ink-gray-7'"
                    >
                      <span dir="ltr" class="inline-block">{{ formatSignedAmount(tx) }}</span>
                    </p>
                  </div>
                  <p v-if="tx.note" class="text-xs text-ink-gray-5">{{ tx.note }}</p>
                  <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 text-xs tabular-nums text-ink-gray-5">
                    <span>{{ shortDateTime(tx.processed_at || tx.creation) }}</span>
                    <span>{{ __('Balance {0}', [moneyIn(tx.balance_after, tx.currency || card.currency)]) }}</span>
                  </div>
                  <div
                    v-if="(tx.reference_doctype === 'Sales Order' && tx.reference_name) || tx.payment_entry || tx.journal_entry"
                    class="flex flex-wrap items-center gap-x-3 gap-y-1 pt-0.5 text-xs text-ink-gray-6"
                  >
                    <router-link
                      v-if="tx.reference_doctype === 'Sales Order' && tx.reference_name"
                      :to="orderRoute(tx.reference_name)"
                      class="inline-flex items-center gap-1 font-medium text-ink-gray-8 hover:underline"
                    >
                      <span>{{ tx.reference_name }}</span>
                      <span class="lucide-arrow-right size-3 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
                    </router-link>
                    <a
                      v-if="tx.payment_entry"
                      :href="erpnextLink('Payment Entry', tx.payment_entry)"
                      target="_blank"
                      rel="noopener"
                      class="inline-flex items-center gap-0.5 hover:text-ink-gray-9 hover:underline"
                    >
                      <span>{{ tx.payment_entry }}</span>
                      <span class="lucide-arrow-up-right size-3 text-ink-gray-5" aria-hidden="true" />
                    </a>
                    <a
                      v-if="tx.journal_entry"
                      :href="erpnextLink('Journal Entry', tx.journal_entry)"
                      target="_blank"
                      rel="noopener"
                      class="inline-flex items-center gap-0.5 hover:text-ink-gray-9 hover:underline"
                    >
                      <span>{{ tx.journal_entry }}</span>
                      <span class="lucide-arrow-up-right size-3 text-ink-gray-5" aria-hidden="true" />
                    </a>
                  </div>
                </li>
              </ul>

              <div v-scroll-fade class="hidden overflow-x-auto sm:block">
                <table class="w-full min-w-[36rem] text-sm">
                  <thead class="border-b border-outline-gray-1 bg-surface-gray-1 text-xs font-medium text-ink-gray-6">
                    <tr>
                      <th class="px-4 py-2.5 text-start font-medium">{{ __('Date') }}</th>
                      <th class="px-4 py-2.5 text-start font-medium">{{ __('Event') }}</th>
                      <th class="px-4 py-2.5 text-start font-medium">{{ __('References') }}</th>
                      <th class="px-4 py-2.5 text-end font-medium">{{ __('Amount') }}</th>
                      <th class="px-4 py-2.5 text-end font-medium">{{ __('Balance') }}</th>
                    </tr>
                  </thead>
                  <tbody class="divide-y divide-outline-gray-1">
                    <tr v-for="tx in transactions" :key="tx.name">
                      <td class="whitespace-nowrap px-4 py-3 tabular-nums text-ink-gray-6">
                        {{ shortDateTime(tx.processed_at || tx.creation) }}
                      </td>
                      <td class="px-4 py-3">
                        <p class="font-medium text-ink-gray-8">{{ transactionTypeLabel(tx.transaction_type) }}</p>
                        <p v-if="tx.note" class="mt-0.5 text-xs text-ink-gray-5">{{ tx.note }}</p>
                      </td>
                      <td class="px-4 py-3">
                        <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
                          <router-link
                            v-if="tx.reference_doctype === 'Sales Order' && tx.reference_name"
                            :to="orderRoute(tx.reference_name)"
                            class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
                          >
                            <span>{{ tx.reference_name }}</span>
                            <span class="lucide-arrow-right size-3 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
                          </router-link>
                          <a
                            v-if="tx.payment_entry"
                            :href="erpnextLink('Payment Entry', tx.payment_entry)"
                            target="_blank"
                            rel="noopener"
                            class="inline-flex items-center gap-0.5 text-ink-gray-7 hover:text-ink-gray-9 hover:underline"
                          >
                            <span>{{ tx.payment_entry }}</span>
                            <span class="lucide-arrow-up-right size-3 text-ink-gray-5" aria-hidden="true" />
                          </a>
                          <a
                            v-if="tx.journal_entry"
                            :href="erpnextLink('Journal Entry', tx.journal_entry)"
                            target="_blank"
                            rel="noopener"
                            class="inline-flex items-center gap-0.5 text-ink-gray-7 hover:text-ink-gray-9 hover:underline"
                          >
                            <span>{{ tx.journal_entry }}</span>
                            <span class="lucide-arrow-up-right size-3 text-ink-gray-5" aria-hidden="true" />
                          </a>
                          <span
                            v-if="!tx.reference_name && !tx.payment_entry && !tx.journal_entry"
                            class="text-ink-gray-4"
                          >
                            —
                          </span>
                        </div>
                      </td>
                      <td
                        class="whitespace-nowrap px-4 py-3 text-end font-medium tabular-nums"
                        :class="Number(tx.amount) > 0 ? 'text-ink-green-6' : Number(tx.amount) < 0 ? 'text-ink-red-6' : 'text-ink-gray-7'"
                      >
                        <span dir="ltr" class="inline-block">{{ formatSignedAmount(tx) }}</span>
                      </td>
                      <td class="whitespace-nowrap px-4 py-3 text-end tabular-nums text-ink-gray-8">
                        {{ moneyIn(tx.balance_after, tx.currency || card.currency) }}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </template>
            <p v-else class="px-4 py-8 text-center text-sm text-ink-gray-5">
              {{ __('No transactions recorded yet.') }}
            </p>
          </section>

          <section v-if="!hasRail" class="rounded-5 border border-outline-gray-1 bg-surface-base">
            <GiftCardRail :card="card" part="details" stacked @updated="cardRequest.reload()" />
          </section>

          <RecordActivity
            :key="card.name"
            doctype="Commera Gift Card"
            :name="card.name"
            :empty-label="__('No comments yet.')"
          />
        </div>
      </ScrollArea>

      <aside v-if="hasRail" class="flex w-80 shrink-0 flex-col border-s border-outline-gray-1">
        <ScrollArea v-scroll-fade class="min-h-0 flex-1">
          <GiftCardRail :card="card" part="all" @updated="cardRequest.reload()" />
        </ScrollArea>
      </aside>
    </div>

    <Dialog
      v-model:open="disableDialogOpen"
      :title="__('Disable this gift card permanently?')"
      size="sm"
      :dismissible="!disableAction.loading"
    >
      <template #default>
        <div class="space-y-3">
          <Alert
            theme="red"
            :title="__('This cannot be undone')"
            :description="__('Once disabled, this gift card can never be re-enabled or redeemed again.')"
          />
          <FormControl
            v-model="disableReason"
            type="text"
            :label="__('Reason (optional)')"
            :placeholder="__('e.g. Refunded or compromised code')"
          />
          <Checkbox
            v-if="Number(card.balance || 0) > 0"
            v-model="recognizeBreakage"
            :label="__('Recognize remaining {0} as breakage income', [moneyIn(card.balance, card.currency)])"
          />
        </div>
      </template>

      <template #actions>
        <div class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            class="w-full sm:w-auto"
            variant="subtle"
            theme="gray"
            :label="__('Cancel')"
            :disabled="disableAction.loading"
            @click="disableDialogOpen = false"
          />
          <Button
            class="w-full sm:w-auto"
            variant="solid"
            theme="red"
            :label="__('Disable permanently')"
            :loading="disableAction.loading"
            @click="confirmDisable"
          />
        </div>
      </template>
    </Dialog>
  </template>

  <template v-else-if="cardRequest.loading">
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/gift-cards')"
      :breadcrumbs="[{ label: __('Gift cards'), route: listRoute('/gift-cards') }, { label: route.params.id }]"
    />

    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea class="min-w-0 flex-1">
        <div class="mx-auto max-w-[56rem] space-y-6 px-3 pb-16 pt-5 sm:px-5">
          <Skeleton class="h-36 w-full rounded-5" />
          <Skeleton class="h-28 w-full rounded-5" />
          <Skeleton class="h-60 w-full rounded-5" />
        </div>
      </ScrollArea>
      <aside v-if="hasRail" class="flex w-80 shrink-0 flex-col gap-4 border-s border-outline-gray-1 p-4">
        <Skeleton class="h-24 w-full rounded-4" />
        <Skeleton class="h-20 w-full rounded-4" />
        <Skeleton class="h-24 w-full rounded-4" />
        <Skeleton class="h-28 w-full rounded-4" />
      </aside>
    </div>
  </template>

  <template v-else>
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/gift-cards')"
      :breadcrumbs="[{ label: __('Gift cards'), route: listRoute('/gift-cards') }, { label: route.params.id }]"
    />
    <PageBody width="narrow">
      <EmptyState
        :icon="loadFailure.icon"
        :title="loadFailure.title"
        :description="loadFailure.description"
      >
        <template #actions>
          <Button
            v-if="canRetryLoad"
            :label="__('Try again')"
            variant="solid"
            theme="gray"
            @click="cardRequest.reload()"
          />
          <Button :label="__('Back to gift cards')" variant="subtle" theme="gray" route="/gift-cards" />
        </template>
      </EmptyState>
    </PageBody>
  </template>
</template>

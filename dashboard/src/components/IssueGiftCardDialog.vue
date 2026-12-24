<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  Alert,
  Button,
  Checkbox,
  Combobox,
  DatePicker,
  Dialog,
  FormControl,
  Select,
  Switch,
  Textarea,
  toast,
} from 'frappe-ui'
import StatusBadge from './StatusBadge.vue'
import { newRequestKey, trySubmit, useAdminAction } from '../data/api'
import { bootValue } from '../data/boot'
import { errorMessage } from '../data/errors'
import { longDate, moneyIn } from '../data/format'
import {
  buildIssuePayload,
  createRevealState,
  describeIssueEmailDelivery,
  getCurrencyOptions,
  giftCardStatusKey,
  isScheduledFutureDate,
  validateIssueDraft,
  writeTextToClipboard,
} from '../data/giftCards'
import { useLinkSearch } from '../data/linkSearch'
import { __ } from '../data/translation'
import { giftCardRoute } from '../ia/routes'

const props = defineProps({
  defaultCustomer: { type: String, default: '' },
  recipientEmailEnabled: { type: Boolean, default: true },
  issuedEmailEnabled: { type: Boolean, default: true },
})

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['issued'])

const router = useRouter()

const defaultCurrency = bootValue('currency', 'INR')
const currencyOptions = computed(() => getCurrencyOptions())

function blankDraft() {
  return {
    initialValue: '',
    currency: defaultCurrency,
    codeMode: 'auto',
    customCode: '',
    customer: props.defaultCustomer || '',
    purchaserEmail: '',
    sendToRecipient: false,
    recipientName: '',
    recipientEmail: '',
    recipientMessage: '',
    sendOn: '',
    expiresOn: '',
    note: '',
    sendEmail: true,
  }
}

const draft = reactive(blankDraft())
const errors = ref({})
const requestKey = ref(newRequestKey())
const reveal = createRevealState()
const submitting = ref(false)
const showCustomCode = ref(false)
const showExpirationDate = ref(false)
const showInternalNote = ref(false)
const copied = ref(false)
const copyFailed = ref(false)
let copiedTimer = null

const issueAction = useAdminAction('gift_cards.issue_gift_card')
const resendAction = useAdminAction('gift_cards.resend_notification', { quiet: true })

const customerSearch = useLinkSearch(
  'discounts.search_targets',
  () => ({ target_type: 'Customer' }),
  () => draft.customer,
)

const customerOptions = computed(() => {
  const found = customerSearch.results.data ?? []
  const merged = new Map(found.map((option) => [option.value, option]))
  if (draft.customer && !merged.has(draft.customer)) {
    merged.set(draft.customer, { label: draft.customer, value: draft.customer })
  }
  return [...merged.values()]
})

const isScheduled = computed(() => isScheduledFutureDate(draft.sendToRecipient, draft.sendOn))

const emailDelivery = computed(() =>
  describeIssueEmailDelivery(
    {
      customer: draft.customer,
      purchaserEmail: draft.purchaserEmail,
      sendToRecipient: draft.sendToRecipient,
      recipientEmail: draft.recipientEmail,
      sendOn: draft.sendOn,
      recipientEmailEnabled: props.recipientEmailEnabled,
      issuedEmailEnabled: props.issuedEmailEnabled,
    },
    longDate,
  ),
)

const dialogTitle = computed(() => (reveal.hasCode.value ? __('Gift card issued') : __('Issue gift card')))

function clearCopyFeedback() {
  clearTimeout(copiedTimer)
  copiedTimer = null
  copied.value = false
  copyFailed.value = false
}

function openCustomCode() {
  showCustomCode.value = true
  draft.codeMode = 'custom'
}

function closeCustomCode() {
  showCustomCode.value = false
  draft.codeMode = 'auto'
  draft.customCode = ''
  if (errors.value.customCode) {
    const next = { ...errors.value }
    delete next.customCode
    errors.value = next
  }
}

function resetForm() {
  Object.assign(draft, blankDraft())
  errors.value = {}
  requestKey.value = newRequestKey()
  showCustomCode.value = false
  showExpirationDate.value = false
  showInternalNote.value = false
  clearCopyFeedback()
  reveal.clear()
}

watch(open, (isOpen) => {
  if (isOpen) {
    resetForm()
  } else {
    // Wipe plaintext code immediately whenever the dialog closes.
    clearCopyFeedback()
    reveal.clear()
  }
})

onBeforeUnmount(clearCopyFeedback)

async function submit() {
  if (submitting.value) return
  const nextErrors = validateIssueDraft(draft)
  errors.value = nextErrors
  if (Object.keys(nextErrors).length) return

  submitting.value = true
  try {
    const payload = buildIssuePayload(
      { ...draft, timezoneOffset: new Date().getTimezoneOffset() },
      requestKey.value,
    )
    const ok = await trySubmit(issueAction, payload)
    if (!ok || !issueAction.data) return

    const { gift_card: issuedCard, code } = issueAction.data
    let emailWarning = null

    const relevantEmailEnabled = draft.sendToRecipient
      ? props.recipientEmailEnabled
      : props.issuedEmailEnabled

    if (
      emailDelivery.value.mode === 'toggle' &&
      relevantEmailEnabled &&
      draft.sendEmail &&
      issuedCard &&
      issuedCard.status !== 'Scheduled'
    ) {
      const target = draft.sendToRecipient ? 'recipient' : 'customer'
      try {
        await resendAction.submit({ name: issuedCard.name, target })
      } catch (error) {
        emailWarning = __('Gift card was issued, but the email could not be sent: {0}', [errorMessage(error)])
      }
    }

    reveal.show({ gift_card: issuedCard, code, emailWarning })
    emit('issued', issuedCard)
  } finally {
    submitting.value = false
  }
}

async function copyCode() {
  if (!reveal.code.value) return
  copyFailed.value = false
  const ok = await writeTextToClipboard(reveal.code.value)
  if (!ok) {
    copied.value = false
    copyFailed.value = true
    return
  }
  copied.value = true
  clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => (copied.value = false), 2000)
  toast.success(__('Gift card code copied'), { duration: 2000 })
}

function openIssuedCard() {
  const cardName = reveal.card.value?.name
  open.value = false
  if (cardName) router.push(giftCardRoute(cardName))
}
</script>

<template>
  <Dialog v-model:open="open" :title="dialogTitle" size="lg" :dismissible="!submitting">
    <template #default>
      <div v-if="reveal.hasCode.value && reveal.card.value" class="-mb-2 space-y-4">
        <Alert
          theme="amber"
          :title="__('Save or copy this code now')"
          :description="__('For security, this full gift card code is shown only once and cannot be viewed again after you close this dialog.')"
        />

        <div class="rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-4">
          <p class="text-xs font-medium text-ink-gray-6">{{ __('Gift card code') }}</p>
          <div class="mt-2 flex flex-wrap items-center justify-between gap-3">
            <code
              dir="ltr"
              class="min-w-0 select-all font-mono text-xl font-semibold tracking-wider text-ink-gray-9"
              :class="
                String(reveal.code.value || '').length > 20
                  ? 'whitespace-normal break-words [overflow-wrap:anywhere]'
                  : 'whitespace-nowrap'
              "
            >
              {{ reveal.code.value }}
            </code>
            <Button
              class="min-w-28 shrink-0 justify-center"
              variant="solid"
              theme="gray"
              :icon-left="copied ? 'lucide-check' : 'lucide-copy'"
              :label="copied ? __('Copied') : __('Copy code')"
              @click="copyCode"
            />
          </div>
          <p v-if="copyFailed" class="mt-2 text-xs text-ink-red-7" role="alert">
            {{ __("Couldn't copy. Select the code to copy it manually.") }}
          </p>
        </div>

        <Alert
          v-if="reveal.emailWarning.value"
          theme="amber"
          :title="__('Email not sent')"
          :description="reveal.emailWarning.value"
        />

        <dl class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1 px-4 text-sm">
          <div class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Initial value') }}</dt>
            <dd class="font-medium tabular-nums text-ink-gray-9">
              {{ moneyIn(reveal.card.value.initial_value, reveal.card.value.currency) }}
            </dd>
          </div>
          <div class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Status') }}</dt>
            <dd>
              <StatusBadge :status="giftCardStatusKey(reveal.card.value.status)" />
            </dd>
          </div>
          <div class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Expires') }}</dt>
            <dd class="text-ink-gray-8">
              {{ reveal.card.value.expires_on ? longDate(reveal.card.value.expires_on) : __('Never') }}
            </dd>
          </div>
          <div v-if="reveal.card.value.recipient_email" class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Recipient') }}</dt>
            <dd class="truncate text-ink-gray-8">
              {{ reveal.card.value.recipient_name ? `${reveal.card.value.recipient_name} · ${reveal.card.value.recipient_email}` : reveal.card.value.recipient_email }}
            </dd>
          </div>
        </dl>
      </div>

      <form v-else id="issue-gift-card-form" class="-mb-2 space-y-4" @submit.prevent="submit">
        <div class="grid grid-cols-[minmax(0,1fr)_6.5rem] gap-3 sm:grid-cols-[minmax(0,1fr)_8.5rem] sm:gap-4">
          <!-- min-w-0 prevents inputs from pushing past their grid track. -->
          <div class="min-w-0">
            <FormControl
              v-model="draft.initialValue"
              type="number"
              inputmode="decimal"
              min="0.01"
              step="0.01"
              required
              :label="__('Initial value')"
              :placeholder="__('e.g. 500')"
              :error="errors.initialValue"
            />
          </div>
          <div class="min-w-0">
            <Select
              v-model="draft.currency"
              class="w-full"
              :label="__('Currency')"
              :options="currencyOptions"
            />
          </div>
        </div>

        <div class="grid gap-4 sm:grid-cols-[repeat(2,minmax(0,1fr))]">
          <!-- min-w-0 keeps the Combobox inside its half-width track so it never overlaps the sibling field. -->
          <div class="min-w-0">
            <Combobox
              v-model="draft.customer"
              v-model:open="customerSearch.open.value"
              v-model:query="customerSearch.query.value"
              class="w-full"
              :label="__('Customer (optional)')"
              :options="customerOptions"
              :filterable="false"
              :loading="customerSearch.results.loading"
              :placeholder="__('Search customers')"
            />
          </div>
          <div class="min-w-0">
            <FormControl
              v-model="draft.purchaserEmail"
              type="email"
              :label="__('Customer email (optional)')"
              :placeholder="__('name@example.com')"
            />
          </div>
        </div>

        <div class="space-y-3 rounded-5 border border-outline-gray-1 p-3.5">
          <div class="flex items-center justify-between gap-3">
            <div class="min-w-0">
              <p class="text-sm font-medium text-ink-gray-8">{{ __('Send to a recipient') }}</p>
              <p class="text-xs text-ink-gray-5">
                {{ __('Deliver this gift card to someone else with an optional message and send date.') }}
              </p>
            </div>
            <Switch
              size="sm"
              :aria-label="__('Send to a recipient')"
              v-model="draft.sendToRecipient"
            />
          </div>

          <div v-if="draft.sendToRecipient" class="space-y-3 border-t border-outline-gray-1 pt-3">
            <div class="grid gap-3 sm:grid-cols-[repeat(2,minmax(0,1fr))]">
              <div class="min-w-0">
                <FormControl
                  v-model="draft.recipientEmail"
                  type="email"
                  required
                  :label="__('Recipient email')"
                  :placeholder="__('recipient@example.com')"
                  :error="errors.recipientEmail"
                />
              </div>
              <div class="min-w-0">
                <FormControl
                  v-model="draft.recipientName"
                  type="text"
                  :label="__('Recipient name (optional)')"
                />
              </div>
            </div>
            <Textarea
              v-model="draft.recipientMessage"
              :rows="2"
              :label="__('Personal message (optional)')"
              :placeholder="__('Add a personal note...')"
            />
            <div class="sm:w-56">
              <DatePicker
                v-model="draft.sendOn"
                :label="__('Send on (optional)')"
                :description="__('Leave blank to send right away.')"
              />
            </div>
            <div
              v-if="emailDelivery.mode === 'scheduled'"
              class="flex items-start gap-2 rounded-4 bg-surface-gray-1 px-3 py-2 text-xs text-ink-gray-7"
              role="status"
            >
              <span class="lucide-calendar-clock mt-0.5 size-3.5 shrink-0 text-ink-gray-5" aria-hidden="true" />
              <span>{{ emailDelivery.label }}</span>
            </div>
            <div
              v-else-if="emailDelivery.mode === 'disabled'"
              class="flex items-start gap-2 rounded-4 bg-surface-amber-1 px-3 py-2 text-xs text-ink-amber-7"
              role="status"
            >
              <span class="lucide-info mt-0.5 size-3.5 shrink-0 text-ink-amber-6" aria-hidden="true" />
              <span>{{ emailDelivery.label }}</span>
            </div>
            <Checkbox
              v-else-if="emailDelivery.mode === 'toggle'"
              v-model="draft.sendEmail"
              :label="emailDelivery.label"
            />
          </div>
        </div>

        <div
          v-if="!draft.sendToRecipient && emailDelivery.mode === 'disabled'"
          class="flex items-start gap-2 rounded-4 bg-surface-amber-1 px-3 py-2 text-xs text-ink-amber-7"
          role="status"
        >
          <span class="lucide-info mt-0.5 size-3.5 shrink-0 text-ink-amber-6" aria-hidden="true" />
          <span>{{ emailDelivery.label }}</span>
        </div>
        <Checkbox
          v-else-if="!draft.sendToRecipient && emailDelivery.mode === 'toggle'"
          v-model="draft.sendEmail"
          :label="emailDelivery.label"
        />

        <div v-if="showCustomCode" class="space-y-1.5">
          <FormControl
            v-model="draft.customCode"
            type="text"
            dir="ltr"
            :label="__('Custom code')"
            :placeholder="__('WELCOME-2026')"
            :description="__('At least 8 letters or numbers. Hyphens and spaces are ignored at checkout.')"
            :error="errors.customCode"
          />
          <Button
            class="-ms-2"
            variant="ghost"
            theme="gray"
            size="sm"
            :label="__('Use auto-generated code')"
            @click="closeCustomCode"
          />
        </div>

        <div
          v-if="showExpirationDate || showInternalNote"
          :class="showExpirationDate && showInternalNote ? 'grid gap-4 sm:grid-cols-[repeat(2,minmax(0,1fr))]' : 'space-y-4'"
        >
          <div v-if="showExpirationDate" class="min-w-0">
            <DatePicker
              v-model="draft.expiresOn"
              :label="__('Expiration date (optional)')"
              :description="__('Leave blank to use your store default policy.')"
            />
          </div>
          <div v-if="showInternalNote" class="min-w-0">
            <Textarea
              v-model="draft.note"
              :rows="2"
              :label="__('Internal note (optional)')"
              :placeholder="__('Visible to staff only')"
            />
          </div>
        </div>

        <div
          v-if="!showCustomCode || !showExpirationDate || !showInternalNote"
          class="flex flex-wrap items-center gap-2"
        >
          <Button
            v-if="!showCustomCode"
            variant="subtle"
            theme="gray"
            size="sm"
            icon-left="lucide-plus"
            :label="__('Custom code')"
            @click="openCustomCode"
          />
          <Button
            v-if="!showExpirationDate"
            variant="subtle"
            theme="gray"
            size="sm"
            icon-left="lucide-plus"
            :label="__('Expiration date')"
            @click="showExpirationDate = true"
          />
          <Button
            v-if="!showInternalNote"
            variant="subtle"
            theme="gray"
            size="sm"
            icon-left="lucide-plus"
            :label="__('Internal note')"
            @click="showInternalNote = true"
          />
        </div>
      </form>
    </template>

    <template #actions>
      <div v-if="reveal.hasCode.value" class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Issue another')"
          @click="resetForm"
        />
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('View gift card')"
          @click="openIssuedCard"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          :label="__('Done')"
          @click="open = false"
        />
      </div>

      <div v-else class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Cancel')"
          :disabled="submitting"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          type="submit"
          form="issue-gift-card-form"
          :label="isScheduled ? __('Schedule gift card') : __('Issue gift card')"
          :loading="submitting"
          :disabled="submitting"
        />
      </div>
    </template>
  </Dialog>
</template>

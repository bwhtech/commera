<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Combobox, DatePicker, FormControl, Textarea, toast } from 'frappe-ui'
import RecognizeBreakageDialog from '../RecognizeBreakageDialog.vue'
import { newRequestKey, trySubmit, useAdminAction } from '../../data/api'
import { erpnextLink } from '../../data/erpnext'
import { longDate, moneyIn } from '../../data/format'
import { cardCapabilities } from '../../data/giftCards'
import { useLinkSearch } from '../../data/linkSearch'
import { __ } from '../../data/translation'
import { customerRoute, orderRoute } from '../../ia/routes'

const props = defineProps({
  card: { type: Object, required: true },
  stacked: { type: Boolean, default: false },
  part: {
    type: String,
    default: 'all',
    validator: (value) => ['all', 'actions', 'details'].includes(value),
  },
})

const emit = defineEmits(['updated'])

const showActions = computed(() => props.part === 'all' || props.part === 'actions')
const showDetails = computed(() => props.part === 'all' || props.part === 'details')

const capabilities = computed(() => cardCapabilities(props.card))
const isDisabled = computed(() => !capabilities.value.canEditCard)
const isFrozen = computed(() => capabilities.value.canUnfreeze)
const canAdjustBalance = computed(() => capabilities.value.canCredit || capabilities.value.canDebit)
const canDeductBalance = computed(() => capabilities.value.canDebit)
const canFreeze = computed(() => capabilities.value.canFreeze)
const canRecognizeBreakage = computed(() => capabilities.value.canRecognizeBreakage)
const hasLifecycleAction = computed(() => canRecognizeBreakage.value || isFrozen.value || canFreeze.value)
const breakageDialogOpen = ref(false)

// Balance adjustments (inline inside the rail, no nested dialogs).
const adjustMode = ref(null)
const adjustAmount = ref('')
const adjustNote = ref('')
const adjustError = ref('')
const adjustKey = ref('')

const creditAction = useAdminAction('gift_cards.credit_gift_card')
const debitAction = useAdminAction('gift_cards.debit_gift_card')
const freezeAction = useAdminAction('gift_cards.freeze_gift_card')
const unfreezeAction = useAdminAction('gift_cards.unfreeze_gift_card')
const updateAction = useAdminAction('gift_cards.update_gift_card')

function startAdjust(mode) {
  adjustMode.value = mode
  adjustAmount.value = ''
  adjustNote.value = ''
  adjustError.value = ''
  adjustKey.value = newRequestKey()
}

function cancelAdjust() {
  adjustMode.value = null
  adjustError.value = ''
}

async function submitAdjust() {
  const amount = Number(adjustAmount.value)
  if (!Number.isFinite(amount) || amount <= 0) {
    adjustError.value = __('Enter an amount greater than zero.')
    return
  }
  if (adjustMode.value === 'debit' && amount > Number(props.card.available_balance || 0)) {
    adjustError.value = __('Cannot deduct more than the available balance of {0}.', [
      moneyIn(props.card.available_balance, props.card.currency),
    ])
    return
  }
  adjustError.value = ''
  const action = adjustMode.value === 'credit' ? creditAction : debitAction
  const ok = await trySubmit(action, {
    name: props.card.name,
    amount,
    note: adjustNote.value.trim() || undefined,
    idempotency_key: adjustKey.value,
  })
  if (!ok) return
  const wasCredit = adjustMode.value === 'credit'
  adjustMode.value = null
  toast.success(
    wasCredit
      ? __('Added {0} to balance', [moneyIn(amount, props.card.currency)])
      : __('Deducted {0} from balance', [moneyIn(amount, props.card.currency)]),
  )
  emit('updated')
}

// Freeze / unfreeze inline flow.
const freezingOpen = ref(false)
const freezeReason = ref('')

async function submitFreeze() {
  const ok = await trySubmit(freezeAction, {
    name: props.card.name,
    reason: freezeReason.value.trim() || undefined,
  })
  if (!ok) return
  freezingOpen.value = false
  freezeReason.value = ''
  toast.success(__('Gift card frozen'))
  emit('updated')
}

async function handleUnfreeze() {
  const ok = await trySubmit(unfreezeAction, { name: props.card.name })
  if (!ok) return
  toast.success(__('Gift card unfrozen'))
  emit('updated')
}

// Inline customer assignment editor.
const editingCustomer = ref(false)
const customerDraft = ref('')
const customerSearch = useLinkSearch(
  'discounts.search_targets',
  () => ({ target_type: 'Customer' }),
  () => customerDraft.value,
)
const customerOptions = computed(() => {
  const found = customerSearch.results.data ?? []
  const merged = new Map(found.map((option) => [option.value, option]))
  if (customerDraft.value && !merged.has(customerDraft.value)) {
    merged.set(customerDraft.value, {
      label: props.card.customer === customerDraft.value && props.card.customer_name
        ? props.card.customer_name
        : customerDraft.value,
      value: customerDraft.value,
    })
  }
  return [...merged.values()]
})

function startEditCustomer() {
  customerDraft.value = props.card.customer || ''
  editingCustomer.value = true
}

async function saveCustomer(nextCustomer = customerDraft.value) {
  const ok = await trySubmit(updateAction, {
    name: props.card.name,
    customer: nextCustomer || '',
  })
  if (!ok) return
  editingCustomer.value = false
  toast.success(__('Customer updated'))
  emit('updated')
}

// Inline expiration date editor.
const editingExpiry = ref(false)
const expiryDraft = ref('')

function startEditExpiry() {
  expiryDraft.value = props.card.expires_on || ''
  editingExpiry.value = true
}

async function saveExpiry(nextDate = expiryDraft.value) {
  const ok = await trySubmit(updateAction, {
    name: props.card.name,
    expires_on: nextDate || '',
  })
  if (!ok) return
  editingExpiry.value = false
  toast.success(__('Expiration date updated'))
  emit('updated')
}

// Inline internal note editor (saves on blur).
const noteDraft = ref(props.card.note || '')
const savedNote = ref(props.card.note || '')
const noteStatus = ref('idle')

watch(
  () => [props.card.name, props.card.note],
  ([_name, nextNote]) => {
    const normalized = nextNote || ''
    if (noteDraft.value === savedNote.value) noteDraft.value = normalized
    savedNote.value = normalized
    noteStatus.value = 'idle'
  },
)

const noteDirty = computed(() => noteDraft.value !== savedNote.value)

async function saveNote() {
  if (isDisabled.value || !noteDirty.value || updateAction.loading) return
  noteStatus.value = 'saving'
  const text = noteDraft.value
  const ok = await trySubmit(updateAction, { name: props.card.name, note: text })
  if (!ok) {
    noteStatus.value = 'failed'
    return
  }
  savedNote.value = text
  noteStatus.value = 'saved'
  emit('updated')
}
</script>

<template>
  <div
    class="divide-y divide-outline-gray-1"
    :class="{
      'sm:grid sm:grid-cols-2 sm:divide-x sm:divide-y-0 sm:rtl:divide-x-reverse':
        stacked && (part === 'details' || (part === 'actions' && canAdjustBalance && hasLifecycleAction)),
    }"
  >
    <template v-if="showActions">
      <section v-if="canAdjustBalance" class="min-w-0 px-4 py-4">
        <p class="text-xs font-medium text-ink-gray-6">{{ __('Balance adjustment') }}</p>
        <div v-if="!adjustMode" class="mt-2.5 flex flex-wrap gap-2">
          <Button
            class="flex-1"
            variant="subtle"
            theme="gray"
            icon-left="lucide-plus"
            :label="__('Add balance')"
            @click="startAdjust('credit')"
          />
          <Button
            v-if="canDeductBalance"
            class="flex-1"
            variant="subtle"
            theme="gray"
            icon-left="lucide-minus"
            :label="__('Deduct balance')"
            :disabled="Number(card.available_balance ?? card.balance ?? 0) <= 0"
            @click="startAdjust('debit')"
          />
        </div>

        <form v-else class="mt-3 space-y-3 rounded-4 bg-surface-gray-1 p-3" @submit.prevent="submitAdjust">
          <div>
            <p class="text-sm font-medium text-ink-gray-8">
              {{ adjustMode === 'credit' ? __('Add balance') : __('Deduct balance') }}
            </p>
            <p v-if="card.status === 'Exhausted' && adjustMode === 'credit'" class="mt-0.5 text-xs text-ink-gray-6">
              {{ __('Adding balance reactivates this card.') }}
            </p>
          </div>
          <FormControl
            v-model="adjustAmount"
            type="number"
            inputmode="decimal"
            min="0.01"
            step="0.01"
            required
            :label="__('Amount ({0})', [card.currency])"
            :error="adjustError"
          />
          <FormControl
            v-model="adjustNote"
            type="text"
            :label="__('Note (optional)')"
            :placeholder="__('Reason for adjustment')"
          />
          <div class="flex justify-end gap-2">
            <Button
              variant="ghost"
              theme="gray"
              size="sm"
              :label="__('Cancel')"
              :disabled="creditAction.loading || debitAction.loading"
              @click="cancelAdjust"
            />
            <Button
              variant="solid"
              theme="gray"
              size="sm"
              type="submit"
              :label="adjustMode === 'credit' ? __('Add balance') : __('Deduct balance')"
              :loading="creditAction.loading || debitAction.loading"
            />
          </div>
        </form>
      </section>

      <section v-if="hasLifecycleAction" class="min-w-0 px-4 py-4">
        <p class="text-xs font-medium text-ink-gray-6">{{ __('Status') }}</p>
        <div class="mt-2.5 space-y-2">
          <Button
            v-if="canRecognizeBreakage"
            class="w-full"
            variant="subtle"
            theme="gray"
            icon-left="lucide-scale"
            :label="__('Recognize breakage')"
            @click="breakageDialogOpen = true"
          />

          <template v-if="isFrozen">
            <Button
              class="w-full"
              variant="subtle"
              theme="gray"
              icon-left="lucide-play"
              :label="__('Unfreeze gift card')"
              :loading="unfreezeAction.loading"
              @click="handleUnfreeze"
            />
          </template>
          <template v-else-if="canFreeze">
            <Button
              v-if="!freezingOpen"
              class="w-full"
              variant="subtle"
              theme="gray"
              icon-left="lucide-pause"
              :label="__('Freeze gift card')"
              @click="freezingOpen = true"
            />
            <form v-else class="space-y-2.5 rounded-4 bg-surface-gray-1 p-3" @submit.prevent="submitFreeze">
              <p class="text-xs text-ink-gray-6">
                {{ __('Temporarily blocks redemptions at checkout until you unfreeze it.') }}
              </p>
              <FormControl
                v-model="freezeReason"
                type="text"
                :label="__('Freeze reason (optional)')"
                :placeholder="__('e.g. Suspected fraud review')"
              />
              <div class="flex justify-end gap-2">
                <Button
                  variant="ghost"
                  theme="gray"
                  size="sm"
                  :label="__('Cancel')"
                  :disabled="freezeAction.loading"
                  @click="freezingOpen = false"
                />
                <Button
                  variant="solid"
                  theme="gray"
                  size="sm"
                  type="submit"
                  :label="__('Freeze gift card')"
                  :loading="freezeAction.loading"
                />
              </div>
            </form>
          </template>
        </div>
      </section>
    </template>

    <template v-if="showDetails">
      <div class="min-w-0 divide-y divide-outline-gray-1">
        <section class="min-w-0 px-4 py-4">
          <div class="flex items-center justify-between gap-2">
            <p class="text-xs font-medium text-ink-gray-6">{{ __('Customer') }}</p>
            <Button
              v-if="!isDisabled && !editingCustomer"
              variant="ghost"
              size="sm"
              :label="card.customer ? __('Change') : __('Assign')"
              @click="startEditCustomer"
            />
          </div>

          <div v-if="editingCustomer" class="mt-2 space-y-2.5">
            <Combobox
              v-model="customerDraft"
              v-model:open="customerSearch.open.value"
              v-model:query="customerSearch.query.value"
              class="w-full"
              :options="customerOptions"
              :filterable="false"
              :loading="customerSearch.results.loading"
              :placeholder="__('Search customers')"
            />
            <div class="flex flex-wrap items-center justify-between gap-2">
              <Button
                v-if="card.customer"
                variant="ghost"
                theme="red"
                size="sm"
                :label="__('Remove customer')"
                :disabled="updateAction.loading"
                @click="saveCustomer('')"
              />
              <span v-else />
              <div class="flex gap-1.5">
                <Button
                  variant="ghost"
                  theme="gray"
                  size="sm"
                  :label="__('Cancel')"
                  :disabled="updateAction.loading"
                  @click="editingCustomer = false"
                />
                <Button
                  variant="solid"
                  theme="gray"
                  size="sm"
                  :label="__('Save customer')"
                  :loading="updateAction.loading"
                  @click="saveCustomer()"
                />
              </div>
            </div>
          </div>

          <template v-else>
            <router-link
              v-if="card.customer"
              :to="customerRoute(card.customer)"
              class="mt-1.5 inline-flex items-center gap-1 text-base font-medium text-ink-gray-9 hover:underline"
            >
              <span class="truncate">{{ card.customer_name || card.customer }}</span>
              <span class="lucide-arrow-right size-3.5 shrink-0 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
            </router-link>
            <p v-else class="mt-1.5 text-sm text-ink-gray-5">{{ __('No customer assigned.') }}</p>
            <p v-if="card.purchaser_email" class="mt-1 truncate text-sm text-ink-gray-6">
              {{ card.purchaser_email }}
            </p>
          </template>
        </section>

        <section v-if="card.sales_order || card.issue_journal_entry || card.breakage_journal_entry" class="min-w-0 space-y-2 px-4 py-4">
          <p class="text-xs font-medium text-ink-gray-6">{{ __('Origin and accounting') }}</p>
          <div v-if="card.sales_order" class="flex items-center justify-between gap-2 text-sm">
            <span class="text-ink-gray-6">{{ __('Origin order') }}</span>
            <router-link
              :to="orderRoute(card.sales_order)"
              class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
            >
              <span>{{ card.sales_order }}</span>
              <span class="lucide-arrow-right size-3.5 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
            </router-link>
          </div>
          <div v-if="card.issue_journal_entry" class="flex items-center justify-between gap-2 text-sm">
            <span class="text-ink-gray-6">{{ __('Issue entry') }}</span>
            <a
              :href="erpnextLink('Journal Entry', card.issue_journal_entry)"
              target="_blank"
              rel="noopener"
              class="inline-flex items-center gap-1 font-medium text-ink-gray-8 hover:underline"
            >
              <span>{{ card.issue_journal_entry }}</span>
              <span class="lucide-arrow-up-right size-3 text-ink-gray-5" aria-hidden="true" />
            </a>
          </div>
          <div v-if="card.breakage_journal_entry" class="flex items-center justify-between gap-2 text-sm">
            <span class="text-ink-gray-6">{{ __('Breakage entry') }}</span>
            <a
              :href="erpnextLink('Journal Entry', card.breakage_journal_entry)"
              target="_blank"
              rel="noopener"
              class="inline-flex items-center gap-1 font-medium text-ink-gray-8 hover:underline"
            >
              <span>{{ card.breakage_journal_entry }}</span>
              <span class="lucide-arrow-up-right size-3 text-ink-gray-5" aria-hidden="true" />
            </a>
          </div>
        </section>
      </div>

      <div class="min-w-0 divide-y divide-outline-gray-1">
        <section class="min-w-0 px-4 py-4">
          <div class="flex items-center justify-between gap-2">
            <p class="text-xs font-medium text-ink-gray-6">{{ __('Expiration date') }}</p>
            <Button
              v-if="!isDisabled && !editingExpiry"
              variant="ghost"
              size="sm"
              :label="card.expires_on ? __('Edit') : __('Set date')"
              @click="startEditExpiry"
            />
          </div>

          <div v-if="editingExpiry" class="mt-2 space-y-2.5">
            <DatePicker v-model="expiryDraft" />
            <p
              v-if="card.status === 'Expired' && Number(card.balance) > 0 && !card.breakage_journal_entry"
              class="text-xs text-ink-gray-6"
            >
              {{ __('Setting a future date or removing expiration reactivates this gift card.') }}
            </p>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <Button
                v-if="card.expires_on"
                variant="ghost"
                theme="red"
                size="sm"
                :label="__('Remove expiration')"
                :disabled="updateAction.loading"
                @click="saveExpiry('')"
              />
              <span v-else />
              <div class="flex gap-1.5">
                <Button
                  variant="ghost"
                  theme="gray"
                  size="sm"
                  :label="__('Cancel')"
                  :disabled="updateAction.loading"
                  @click="editingExpiry = false"
                />
                <Button
                  variant="solid"
                  theme="gray"
                  size="sm"
                  :label="__('Save date')"
                  :disabled="!expiryDraft"
                  :loading="updateAction.loading"
                  @click="saveExpiry()"
                />
              </div>
            </div>
          </div>

          <p v-else class="mt-1.5 text-base text-ink-gray-8 tabular-nums">
            {{ card.expires_on ? longDate(card.expires_on) : __('Never expires') }}
          </p>
        </section>

        <section class="min-w-0 px-4 py-4">
          <div class="flex items-baseline justify-between gap-2">
            <label for="gift-card-internal-note" class="text-xs font-medium text-ink-gray-6">{{ __('Internal note') }}</label>
            <span
              v-if="noteStatus === 'saving' || noteStatus === 'saved' || noteStatus === 'failed'"
              class="text-xs"
              :class="noteStatus === 'failed' ? 'text-ink-red-7' : 'text-ink-gray-5'"
              role="status"
            >
              {{
                noteStatus === 'saving'
                  ? __('Saving…')
                  : noteStatus === 'saved'
                    ? __('Saved')
                    : __('Could not save')
              }}
            </span>
          </div>
          <Textarea
            id="gift-card-internal-note"
            v-model="noteDraft"
            class="mt-1.5 w-full"
            :rows="2"
            :disabled="isDisabled"
            :placeholder="__('Visible to staff only')"
            @blur="saveNote"
          />
        </section>
      </div>
    </template>
  </div>

  <RecognizeBreakageDialog
    v-if="showActions"
    v-model:open="breakageDialogOpen"
    :gift-card="card"
    @recognized="emit('updated')"
  />
</template>

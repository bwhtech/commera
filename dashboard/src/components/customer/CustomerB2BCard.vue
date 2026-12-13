<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dialog, Progress, Select, Skeleton, Switch, TextInput, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import StatusBadge from '../StatusBadge.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { formatGroupedNumber, moneyIn, symbolFor } from '../../data/format'
import { __ } from '../../data/translation'

const props = defineProps({
  customerId: { type: String, required: true },
  customerName: { type: String, default: '' },
})
const emit = defineEmits(['status-changed'])

const b2bRequest = useAdminRead('b2b.get_customer_b2b', {
  params: () => ({ customer: props.customerId }),
  refetch: true,
  quiet: true,
})
const b2b = computed(() => b2bRequest.data)

const saveAction = useAdminAction('b2b.save_customer_b2b')
const approveAction = useAdminAction('b2b.approve_b2b_customer')
const rejectAction = useAdminAction('b2b.reject_b2b_customer')
const addBuyerAction = useAdminAction('b2b.add_company_buyer')
const removeBuyerAction = useAdminAction('b2b.remove_company_buyer')

const taxId = ref('')
const priceList = ref('')
const paymentTerms = ref('')
const allowNetTerms = ref(false)
const creditLimitRaw = ref(0)
const creditLimitDraft = ref('')
const creditFocused = ref(false)
const savingField = ref(null)
const removingBuyer = ref(null)

const newBuyerEmail = ref('')
const newBuyerName = ref('')
const showBuyerForm = ref(false)
const showPendingTerms = ref(false)
const declineOpen = ref(false)

watch(
  b2b,
  (data) => {
    if (!data) return
    taxId.value = data.tax_id || ''
    priceList.value = data.default_price_list || ''
    paymentTerms.value = data.payment_terms || ''
    allowNetTerms.value = Boolean(data.allow_net_terms)
    creditLimitRaw.value = Number(data.credit?.credit_limit) || 0
    if (!creditFocused.value) {
      creditLimitDraft.value = creditLimitRaw.value > 0 ? formatGroupedNumber(creditLimitRaw.value) : ''
    }
  },
  { immediate: true },
)

const isPending = computed(() => b2b.value?.b2b_status === 'Pending')
const isEnrolled = computed(() => Boolean(b2b.value?.b2b_status))
const currencySymbol = computed(() => symbolFor(b2b.value?.currency))

const creditLimitValue = computed(() => Number(b2b.value?.credit?.credit_limit) || 0)
const creditOutstanding = computed(() => Number(b2b.value?.credit?.outstanding) || 0)
const creditAvailable = computed(() => Number(b2b.value?.credit?.available) || 0)
const creditUsedPercent = computed(() => {
  if (!creditLimitValue.value) return 0
  return Math.min(Math.round((creditOutstanding.value / creditLimitValue.value) * 100), 100)
})

const quotesListRoute = computed(() => ({
  path: '/quotes',
  query: { search: props.customerName || props.customerId },
}))

const statusBadgeKey = computed(() => {
  const status = b2b.value?.b2b_status
  if (status === 'Pending') return 'b2b_pending'
  if (status === 'Approved') return 'approved'
  if (status === 'Rejected') return 'rejected'
  return 'draft'
})

const priceListOptions = computed(() => [
  { label: __('Store default'), value: '' },
  ...(b2b.value?.price_lists ?? []).map((name) => ({ label: name, value: name })),
])

const paymentTermsOptions = computed(() => [
  { label: __('Store default'), value: '' },
  ...(b2b.value?.payment_terms_options ?? []).map((name) => ({ label: name, value: name })),
])

async function saveField(fieldKey, patch, labelText) {
  savingField.value = fieldKey
  try {
    const updated = await saveAction.submit({ customer: props.customerId, ...patch })
    if (updated) {
      b2bRequest.data = updated
      toast.success(__('{0} updated', [labelText]))
    }
  } finally {
    savingField.value = null
  }
}

function onCreditFocus() {
  creditFocused.value = true
  creditLimitDraft.value = creditLimitRaw.value > 0 ? String(creditLimitRaw.value) : ''
}

async function onCreditBlur() {
  creditFocused.value = false
  const numeric = Math.max(Number(String(creditLimitDraft.value).replace(/,/g, '')) || 0, 0)
  creditLimitDraft.value = numeric > 0 ? formatGroupedNumber(numeric) : ''
  if (numeric !== creditLimitRaw.value) {
    await saveField('credit_limit', { credit_limit: numeric }, __('Credit limit'))
  }
}

async function approve() {
  if (savingField.value) return
  const updated = await approveAction.submit({ customer: props.customerId })
  if (updated) {
    b2bRequest.data = updated
    emit('status-changed')
    toast.success(__('B2B account approved'))
  }
}

async function confirmReject() {
  const updated = await rejectAction.submit({ customer: props.customerId })
  if (updated) {
    declineOpen.value = false
    b2bRequest.data = updated
    emit('status-changed')
    toast.success(__('B2B application declined'))
  }
}

async function addBuyer() {
  if (!newBuyerEmail.value.trim() || addBuyerAction.loading) return
  const updated = await addBuyerAction.submit({
    customer: props.customerId,
    email: newBuyerEmail.value.trim(),
    first_name: newBuyerName.value.trim() || undefined,
  })
  if (updated) {
    b2bRequest.data = updated
    newBuyerEmail.value = ''
    newBuyerName.value = ''
    showBuyerForm.value = false
    toast.success(__('Company buyer added'))
  }
}

async function removeBuyer(user) {
  removingBuyer.value = user
  try {
    const updated = await removeBuyerAction.submit({ customer: props.customerId, user })
    if (updated) {
      b2bRequest.data = updated
      toast.success(__('Buyer removed'))
    }
  } finally {
    removingBuyer.value = null
  }
}
</script>

<template>
  <section
    v-if="b2bRequest.loading && !b2b"
    class="space-y-4 rounded-5 border border-outline-gray-1 p-4"
  >
    <div class="flex items-center justify-between gap-2">
      <Skeleton class="h-5 w-32 rounded-4" />
      <Skeleton class="h-6 w-20 rounded-4" />
    </div>
    <div class="grid gap-3 sm:grid-cols-2">
      <Skeleton class="h-14 w-full rounded-4" />
      <Skeleton class="h-14 w-full rounded-4" />
    </div>
  </section>

  <section
    v-else-if="b2bRequest.error && !b2b"
    class="rounded-5 border border-outline-gray-1"
  >
    <EmptyState
      compact
      icon="lucide-triangle-alert"
      :title="__('Could not load B2B details')"
      :description="errorMessage(b2bRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="b2bRequest.reload()" />
    </EmptyState>
  </section>

  <section
    v-else-if="b2b && !isEnrolled"
    class="flex flex-wrap items-center justify-between gap-3 rounded-5 border border-outline-gray-1 p-4"
  >
    <div class="min-w-0">
      <h2 class="text-lg-semibold text-ink-gray-8">{{ __('B2B account') }}</h2>
      <p class="mt-0.5 text-sm text-ink-gray-6">{{ __('Not enrolled in wholesale pricing or invoice terms.') }}</p>
    </div>
    <Button
      :label="__('Enable B2B')"
      variant="subtle"
      theme="gray"
      :loading="approveAction.loading"
      @click="approve"
    />
  </section>

  <section
    v-else-if="b2b"
    class="space-y-4 rounded-5 border p-4"
    :class="isPending ? 'border-outline-amber-2 bg-surface-amber-1/25' : 'border-outline-gray-1'"
  >
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-2">
        <h2 class="text-lg-semibold text-ink-gray-8">
          {{ isPending ? __('Wholesale application') : __('B2B account') }}
        </h2>
        <StatusBadge :status="statusBadgeKey" />
      </div>
      <div class="flex items-center gap-2">
        <router-link
          v-if="!isPending && b2b.quotes_count > 0"
          :to="quotesListRoute"
          class="inline-flex items-center gap-1 rounded-4 px-2 py-1 text-sm font-medium text-ink-gray-7 hover:bg-surface-gray-2 hover:text-ink-gray-9"
        >
          <span>{{ b2b.quotes_count === 1 ? __('1 quote') : __('{0} quotes', [b2b.quotes_count]) }}</span>
          <span class="lucide-arrow-right size-3.5 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
        </router-link>
        <template v-if="b2b.b2b_status !== 'Approved'">
          <Button
            v-if="isPending"
            :label="__('Decline')"
            variant="ghost"
            theme="red"
            :disabled="approveAction.loading || rejectAction.loading"
            @click="declineOpen = true"
          />
          <Button
            :label="isPending ? __('Approve') : __('Enable B2B')"
            variant="solid"
            :loading="approveAction.loading"
            :disabled="rejectAction.loading || Boolean(savingField)"
            @click="approve"
          />
        </template>
      </div>
    </div>

    <!-- Pending decision summary: application note + Tax ID + applicant first, config behind disclosure. -->
    <template v-if="isPending">
      <dl class="grid gap-3 border-t border-outline-gray-1 pt-3.5 text-sm sm:grid-cols-2">
        <div v-if="b2b.b2b_notes" class="sm:col-span-2">
          <dt class="text-xs font-medium text-ink-gray-6">{{ __('Application note') }}</dt>
          <dd class="mt-1 whitespace-pre-line text-base text-ink-gray-8">{{ b2b.b2b_notes }}</dd>
        </div>
        <div v-if="b2b.tax_id && !showPendingTerms">
          <dt class="text-xs font-medium text-ink-gray-6">{{ __('Tax / VAT ID') }}</dt>
          <dd class="mt-0.5 text-base text-ink-gray-8 tabular-nums">{{ b2b.tax_id }}</dd>
        </div>
        <div v-if="b2b.buyers?.length">
          <dt class="text-xs font-medium text-ink-gray-6">{{ __('Applicant') }}</dt>
          <dd class="mt-0.5 text-base text-ink-gray-8">
            {{ b2b.buyers[0].full_name || b2b.buyers[0].email }}
          </dd>
        </div>
      </dl>

      <div class="border-t border-outline-gray-1 pt-2">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 py-1 text-sm font-medium text-ink-gray-7 hover:text-ink-gray-9"
          :aria-expanded="showPendingTerms"
          @click="showPendingTerms = !showPendingTerms"
        >
          <span>{{ __('Set wholesale terms before approving') }}</span>
          <span :class="showPendingTerms ? 'lucide-chevron-up' : 'lucide-chevron-down'" class="size-4 text-ink-gray-5" aria-hidden="true" />
        </button>
      </div>
    </template>

    <!-- Approved credit balance takes priority right under the header. -->
    <div v-if="!isPending && creditLimitValue > 0" class="space-y-2 border-t border-outline-gray-1 pt-3.5">
      <div class="flex items-center justify-between gap-2 text-sm">
        <span class="font-medium text-ink-gray-8">{{ __('Credit balance') }}</span>
        <span class="text-xs text-ink-gray-5 tabular-nums">{{ __('{0}% used', [creditUsedPercent]) }}</span>
      </div>
      <Progress size="lg" :value="creditUsedPercent" />
      <div class="grid grid-cols-2 gap-4 text-sm">
        <div>
          <p class="text-xs text-ink-gray-6">{{ __('Outstanding') }}</p>
          <p class="mt-0.5 font-medium text-ink-gray-8 tabular-nums">{{ moneyIn(creditOutstanding, b2b.currency) }}</p>
        </div>
        <div class="text-end">
          <p class="text-xs text-ink-gray-6">{{ __('Available credit') }}</p>
          <p class="mt-0.5 font-medium text-ink-gray-9 tabular-nums">{{ moneyIn(creditAvailable, b2b.currency) }}</p>
        </div>
      </div>
    </div>

    <Transition
      enter-active-class="transition duration-200 ease-out motion-reduce:transition-none"
      enter-from-class="opacity-0 -translate-y-1"
      enter-to-class="opacity-100 translate-y-0"
      leave-active-class="transition duration-150 ease-in motion-reduce:transition-none"
      leave-from-class="opacity-100 translate-y-0"
      leave-to-class="opacity-0 -translate-y-1"
    >
      <div v-if="!isPending || showPendingTerms" class="space-y-4">
      <div class="grid gap-4 border-t border-outline-gray-1 pt-3.5 sm:grid-cols-2">
        <label class="flex flex-col gap-1.5">
          <span class="text-sm text-ink-gray-7">{{ __('Tax / VAT ID') }}</span>
          <TextInput
            v-model="taxId"
            :disabled="savingField === 'tax_id'"
            :placeholder="__('Optional tax registration ID')"
            @change="saveField('tax_id', { tax_id: taxId }, __('Tax / VAT ID'))"
          />
        </label>

        <label class="flex flex-col gap-1.5">
          <span class="text-sm text-ink-gray-7">{{ __('Credit limit') }}</span>
          <TextInput
            v-model="creditLimitDraft"
            type="text"
            inputmode="decimal"
            :disabled="savingField === 'credit_limit'"
            :placeholder="__('0 for unlimited')"
            @focus="onCreditFocus"
            @blur="onCreditBlur"
          >
            <template #prefix>
              <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
            </template>
          </TextInput>
        </label>

        <label class="flex flex-col gap-1.5">
          <span class="text-sm text-ink-gray-7">{{ __('Wholesale price list') }}</span>
          <Select
            :model-value="priceList"
            :options="priceListOptions"
            :disabled="savingField === 'default_price_list'"
            @update:model-value="saveField('default_price_list', { default_price_list: $event }, __('Wholesale price list'))"
          />
        </label>

        <label class="flex flex-col gap-1.5">
          <span class="text-sm text-ink-gray-7">{{ __('Payment terms') }}</span>
          <Select
            :model-value="paymentTerms"
            :options="paymentTermsOptions"
            :disabled="savingField === 'payment_terms'"
            @update:model-value="saveField('payment_terms', { payment_terms: $event }, __('Payment terms'))"
          />
        </label>
      </div>

      <div class="flex items-center justify-between gap-3 border-t border-outline-gray-1 pt-3.5">
        <div class="min-w-0">
          <p class="text-sm font-medium text-ink-gray-8">{{ __('Pay on invoice') }}</p>
          <p class="text-sm text-ink-gray-6">{{ __('Let buyers from this company order on net terms.') }}</p>
        </div>
        <Switch
          size="sm"
          :model-value="allowNetTerms"
          :disabled="savingField === 'allow_net_terms'"
          @update:model-value="saveField('allow_net_terms', { allow_net_terms: $event ? 1 : 0 }, __('Pay on invoice'))"
        />
      </div>
      </div>
    </Transition>

    <div v-if="!isPending" class="space-y-2.5 border-t border-outline-gray-1 pt-3.5">
      <div class="flex items-center justify-between gap-2">
        <p class="text-sm font-medium text-ink-gray-8">{{ __('Company buyers') }}</p>
        <Button
          :label="showBuyerForm ? __('Cancel') : __('Add buyer')"
          :icon-left="showBuyerForm ? undefined : 'lucide-plus'"
          variant="subtle"
          theme="gray"
          size="sm"
          @click="showBuyerForm = !showBuyerForm"
        />
      </div>

      <ul v-if="b2b.buyers?.length" class="divide-y divide-outline-gray-1">
        <li
          v-for="buyer in b2b.buyers"
          :key="buyer.name"
          class="flex items-center justify-between gap-2 py-2 text-sm first:pt-0 last:pb-0"
        >
          <div class="min-w-0">
            <p class="truncate font-medium text-ink-gray-8">{{ buyer.full_name || buyer.email }}</p>
            <p class="truncate text-xs text-ink-gray-6">{{ buyer.email }}</p>
          </div>
          <Button
            icon="lucide-x"
            variant="ghost"
            size="sm"
            :aria-label="__('Remove {0}', [buyer.email])"
            :loading="removingBuyer === buyer.name"
            @click="removeBuyer(buyer.name)"
          />
        </li>
      </ul>
      <p v-else class="text-sm text-ink-gray-6">{{ __('No buyers yet.') }}</p>

      <Transition
        enter-active-class="transition duration-200 ease-out motion-reduce:transition-opacity"
        enter-from-class="opacity-0 -translate-y-1 motion-reduce:translate-y-0"
        leave-active-class="transition duration-150 ease-in"
        leave-to-class="opacity-0"
      >
        <form v-if="showBuyerForm" class="flex flex-wrap items-end gap-2 pt-1" @submit.prevent="addBuyer">
          <TextInput
            v-model="newBuyerName"
            class="w-full sm:w-40"
            :placeholder="__('Buyer name')"
            :disabled="addBuyerAction.loading"
          />
          <TextInput
            v-model="newBuyerEmail"
            type="email"
            class="min-w-0 flex-1"
            :placeholder="__('buyer@company.com')"
            :disabled="addBuyerAction.loading"
          />
          <Button
            type="submit"
            :label="__('Add')"
            variant="solid"
            size="sm"
            :loading="addBuyerAction.loading"
            :disabled="!newBuyerEmail.trim()"
          />
        </form>
      </Transition>
    </div>

    <div v-if="!isPending && b2b.b2b_notes" class="border-t border-outline-gray-1 pt-3 text-sm">
      <p class="text-xs text-ink-gray-6">{{ __('Application note') }}</p>
      <p class="mt-0.5 whitespace-pre-line text-ink-gray-7">{{ b2b.b2b_notes }}</p>
    </div>

    <Dialog v-model:open="declineOpen" :title="__('Decline B2B application')" size="sm">
      <p class="-mt-2 text-p-sm text-ink-gray-6">
        {{ __('This marks the company as Rejected and removes invoice checkout access. You can re-enable them later.') }}
      </p>
      <template #actions>
        <div class="flex justify-end gap-2">
          <Button variant="ghost" :label="__('Cancel')" @click="declineOpen = false" />
          <Button
            variant="solid"
            theme="red"
            :label="__('Decline application')"
            :loading="rejectAction.loading"
            @click="confirmReject"
          />
        </div>
      </template>
    </Dialog>
  </section>
</template>

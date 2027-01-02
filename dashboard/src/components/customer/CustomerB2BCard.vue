<script setup>
import { computed, ref } from 'vue'
import { Button, Select, Skeleton, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import StatusBadge from '../StatusBadge.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { wholesaleStatus } from '../../data/format'
import { __ } from '../../data/translation'
import { askConfirm } from '../../utils/confirmDialog'

const props = defineProps({
  customerId: { type: String, required: true },
})
const emit = defineEmits(['changed'])

// reka's Select refuses an empty value, so "use the store default" needs a token of its own.
const STORE_DEFAULT = '__store_default__'

const wholesaleRequest = useAdminRead('b2b.get_customer_b2b', {
  params: () => ({ customer: props.customerId }),
  refetch: true,
  quiet: true,
})
const saveAction = useAdminAction('b2b.save_customer_b2b')
const saving = ref(null)

const account = computed(() => wholesaleRequest.data)
const status = computed(() => account.value?.b2b_status ?? '')
const isPending = computed(() => status.value === 'Pending')
const isApproved = computed(() => status.value === 'Approved')

const priceListOptions = computed(() => {
  const fallback = account.value?.default_price_list
  return [
    {
      label: fallback ? __('Default · {0}', [fallback]) : __('Default (not set)'),
      value: STORE_DEFAULT,
    },
    ...(account.value?.price_list_options ?? []).map((name) => ({ label: name, value: name })),
  ]
})
const priceList = computed(() => account.value?.price_list || STORE_DEFAULT)
// Approval needs a list: the customer's own, or the store default from Settings › Wholesale.
const hasPriceList = computed(() => Boolean(account.value?.price_list || account.value?.default_price_list))

const statusLabel = computed(() => {
  if (isPending.value) return __('Pending')
  if (isApproved.value) return __('Approved')
  if (status.value === 'Rejected') return __('Declined')
  return ''
})

const description = computed(() => {
  if (isPending.value) return __('Applied from storefront.')
  if (isApproved.value) return __('Sees wholesale prices.')
  if (status.value === 'Rejected') return __('Retail prices. You can still give access.')
  return __('Shops at retail prices.')
})

async function save(key, patch, done) {
  saving.value = key
  try {
    const updated = await saveAction.submit({ customer: props.customerId, ...patch })
    if (updated) {
      await wholesaleRequest.reload()
      if (patch.b2b_status) emit('changed')
      toast.success(typeof done === 'function' ? done(updated) : done)
    }
  } catch {
    // useAdminAction has already said why.
  } finally {
    saving.value = null
  }
}

function setPriceList(value) {
  const next = value === STORE_DEFAULT ? '' : value
  if (next === (account.value?.price_list || '')) return
  save('price_list', { price_list: next }, __('Price list updated'))
}

const approve = () =>
  save('approve', { b2b_status: 'Approved' }, ({ emailed_to: recipient }) =>
    recipient
      ? __('Wholesale access given and emailed to {0}', [recipient])
      : __('Wholesale access given. No email was sent.'),
  )

async function reject() {
  const confirmed = await askConfirm(
    isApproved.value
      ? {
          title: __('Remove wholesale access?'),
          message: __(
            'They return to retail prices and can no longer open or pay existing wholesale quotes. Past orders stay the same, and they are not emailed.',
          ),
          confirmLabel: __('Remove access'),
          cancelLabel: __('Keep access'),
        }
      : {
          title: __('Decline this request?'),
          message: __('They stay on retail prices and can apply again. They are not emailed automatically.'),
          confirmLabel: __('Decline request'),
          cancelLabel: __('Keep pending'),
        },
  )
  if (!confirmed) return
  save('reject', { b2b_status: 'Rejected' }, isApproved.value ? __('Wholesale access removed') : __('Request declined'))
}
</script>

<template>
  <section v-if="wholesaleRequest.loading && !account" class="rounded-5 border border-outline-gray-1 p-4">
    <div class="flex items-start justify-between gap-3">
      <div class="space-y-2">
        <Skeleton class="h-5 w-36 rounded-4" />
        <Skeleton class="h-4 w-48 rounded-4" />
      </div>
      <Skeleton class="h-7 w-20 rounded-4" />
    </div>
    <div class="mt-4 grid gap-4 border-t border-outline-gray-1 pt-4 sm:grid-cols-2">
      <div class="space-y-2">
        <Skeleton class="h-3.5 w-24 rounded-4" />
        <Skeleton class="h-5 w-40 rounded-4" />
      </div>
      <div class="space-y-2">
        <Skeleton class="h-3.5 w-16 rounded-4" />
        <Skeleton class="h-7 w-full rounded-4 sm:w-64" />
      </div>
    </div>
  </section>

  <section v-else-if="wholesaleRequest.error && !account" class="rounded-5 border border-outline-gray-1">
    <EmptyState
      compact
      icon="lucide-triangle-alert"
      :title="__('Could not load wholesale details')"
      :description="errorMessage(wholesaleRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="wholesaleRequest.reload()" />
    </EmptyState>
  </section>

  <section v-else-if="account" class="rounded-5 border border-outline-gray-1 p-4">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Wholesale') }}</h2>
          <StatusBadge v-if="wholesaleStatus(status)" :status="wholesaleStatus(status)" :label="statusLabel" />
        </div>
        <p v-if="description" class="mt-0.5 text-sm text-ink-gray-6">{{ description }}</p>
      </div>
      <!-- One solid button: approving a request is the only call to action here. -->
      <div class="flex shrink-0 items-center gap-2">
        <Button
          v-if="isPending || isApproved"
          :label="isPending ? __('Decline') : __('Remove access')"
          variant="ghost"
          :disabled="Boolean(saving)"
          :loading="saving === 'reject'"
          @click="reject"
        />
        <Button
          v-if="!isApproved"
          :label="isPending ? __('Approve wholesale') : __('Give wholesale access')"
          :variant="isPending ? 'solid' : 'subtle'"
          :disabled="Boolean(saving) || !hasPriceList"
          :loading="saving === 'approve'"
          @click="approve"
        />
      </div>
    </div>

    <dl class="mt-4 grid items-start gap-4 border-t border-outline-gray-1 pt-4 text-base sm:grid-cols-2">
      <div v-if="account.company_name" class="min-w-0">
        <dt class="text-sm text-ink-gray-6">{{ __('Business name', null, 'Wholesale application') }}</dt>
        <dd class="mt-1 break-words text-ink-gray-8" dir="auto">{{ account.company_name }}</dd>
      </div>
      <div class="min-w-0">
        <dt class="text-sm text-ink-gray-6">
          <label :for="`wholesale-price-list-${customerId}`">{{ __('Price list') }}</label>
        </dt>
        <dd class="mt-1">
          <Select
            :id="`wholesale-price-list-${customerId}`"
            class="w-full sm:w-64 max-sm:h-10"
            :model-value="priceList"
            :options="priceListOptions"
            :disabled="Boolean(saving)"
            @update:model-value="setPriceList"
          />
          <p v-if="!hasPriceList" class="mt-1 text-sm text-ink-gray-6">
            {{ isPending ? __('Pick a price list before approving.') : __('Pick a price list before giving wholesale access.') }}
          </p>
        </dd>
      </div>
      <div v-if="account.notes" class="min-w-0 sm:col-span-2">
        <dt class="text-sm text-ink-gray-6">{{ __('Application note') }}</dt>
        <dd class="mt-1 whitespace-pre-line break-words text-ink-gray-8" dir="auto">{{ account.notes }}</dd>
      </div>
    </dl>
  </section>
</template>

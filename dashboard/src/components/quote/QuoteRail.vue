<script setup>
import { computed } from 'vue'
import { longDate } from '../../data/format'
import { __ } from '../../data/translation'
import { customerRoute, orderRoute } from '../../ia/routes'

const props = defineProps({
  quote: { type: Object, required: true },
  stacked: { type: Boolean, default: false },
})

const sameAddress = computed(() => {
  const ship = props.quote.shipping_address
  const bill = props.quote.billing_address
  if (!ship || !bill) return false
  return ship.name === bill.name || ship.lines?.join(', ') === bill.lines?.join(', ')
})
</script>

<template>
  <div
    class="divide-y divide-outline-gray-1"
    :class="{ 'sm:grid sm:grid-cols-2 sm:divide-x sm:divide-y-0': stacked }"
  >
    <div class="min-w-0 divide-y divide-outline-gray-1">
      <section class="px-4 py-4">
        <p class="text-sm text-ink-gray-6">{{ __('Buyer') }}</p>
        <router-link
          :to="customerRoute(quote.customer)"
          class="mt-1 inline-flex max-w-full items-center gap-1 text-base font-medium text-ink-gray-9 underline decoration-outline-gray-3 underline-offset-2 hover:decoration-ink-gray-8"
        >
          <span class="truncate">{{ quote.company_name }}</span>
          <span class="lucide-arrow-right size-3.5 shrink-0 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
        </router-link>
        <p v-if="quote.customer_name !== quote.company_name" class="mt-0.5 truncate text-sm text-ink-gray-7">
          {{ quote.customer_name }}
        </p>
        <p v-if="quote.contact_email" class="mt-0.5 truncate text-sm text-ink-gray-6">
          {{ quote.contact_email }}
        </p>
      </section>

      <section v-if="quote.buyer_note" class="px-4 py-4">
        <p class="text-sm text-ink-gray-6">{{ __('Buyer note') }}</p>
        <p class="mt-1 whitespace-pre-line text-sm text-ink-gray-8">{{ quote.buyer_note }}</p>
      </section>

      <section class="space-y-2 px-4 py-4">
        <p class="text-sm text-ink-gray-6">{{ __('Details') }}</p>
        <dl class="space-y-1.5 text-sm">
          <div class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Requested') }}</dt>
            <dd class="text-ink-gray-8 tabular-nums">{{ longDate(quote.date) }}</dd>
          </div>
          <div v-if="quote.valid_till && quote.status !== 'Requested'" class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Valid until') }}</dt>
            <dd class="text-ink-gray-8 tabular-nums">{{ longDate(quote.valid_till) }}</dd>
          </div>
          <div v-if="quote.needed_by" class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Needed by') }}</dt>
            <dd class="text-ink-gray-8 tabular-nums">{{ longDate(quote.needed_by) }}</dd>
          </div>
          <div v-if="quote.po_no" class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('PO number') }}</dt>
            <dd class="text-ink-gray-8">{{ quote.po_no }}</dd>
          </div>
          <div v-if="quote.sales_order" class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Order') }}</dt>
            <dd>
              <router-link
                :to="orderRoute(quote.sales_order)"
                class="font-medium text-ink-gray-9 underline decoration-outline-gray-3 underline-offset-2 hover:decoration-ink-gray-8"
              >
                {{ quote.sales_order }}
              </router-link>
            </dd>
          </div>
        </dl>
      </section>
    </div>

    <div class="min-w-0 divide-y divide-outline-gray-1">
      <section class="space-y-3 px-4 py-4">
        <template v-if="sameAddress">
          <div>
            <p class="text-sm text-ink-gray-6">{{ __('Delivery and billing address') }}</p>
            <p class="mt-1 text-sm text-ink-gray-8">{{ quote.shipping_address.lines.join(', ') }}</p>
          </div>
        </template>
        <template v-else>
          <div>
            <p class="text-sm text-ink-gray-6">{{ __('Delivery address') }}</p>
            <p v-if="quote.shipping_address" class="mt-1 text-sm text-ink-gray-8">
              {{ quote.shipping_address.lines.join(', ') }}
            </p>
            <p v-else class="mt-1 text-sm text-ink-gray-5">{{ __('Not set yet') }}</p>
          </div>

          <div class="border-t border-outline-gray-1 pt-3">
            <p class="text-sm text-ink-gray-6">{{ __('Billing address') }}</p>
            <p v-if="quote.billing_address" class="mt-1 text-sm text-ink-gray-8">
              {{ quote.billing_address.lines.join(', ') }}
            </p>
            <p v-else class="mt-1 text-sm text-ink-gray-5">{{ __('Not set yet') }}</p>
          </div>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup>
/** The customer's email (opens the composer) and phone (a tel: link), stacked in the rail or in one row (`inline`). */
import { orderRoute } from '../../ia/routes'
import { emailCustomer } from '../../data/recordEmail'
import { __ } from '../../data/translation'

defineProps({
  customer: { type: Object, required: true },
  inline: { type: Boolean, default: false },
})
</script>

<template>
  <div v-if="customer.email || customer.phone" :class="inline ? 'flex flex-wrap gap-x-4 gap-y-1.5' : 'space-y-1.5'">
    <button
      v-if="customer.email"
      type="button"
      class="flex max-w-full items-center gap-1.5 rounded text-sm text-ink-blue-link hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      :title="__('Email {0}', [customer.email])"
      @click="emailCustomer('Customer', customer.id, customer.email)"
    >
      <span class="lucide-mail size-3.5 shrink-0" aria-hidden="true" />
      <span class="truncate">{{ customer.email }}</span>
    </button>
    <a
      v-if="customer.phone"
      :href="`tel:${customer.phone}`"
      class="flex max-w-full items-center gap-1.5 rounded text-sm text-ink-gray-7 hover:text-ink-gray-9 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      :title="__('Call {0}', [customer.phone])"
    >
      <span class="lucide-phone size-3.5 shrink-0" aria-hidden="true" />
      <span class="truncate tabular-nums">{{ customer.phone }}</span>
    </a>
  </div>
  <div v-else-if="customer.last_order_contact?.email || customer.last_order_contact?.phone" class="space-y-1 text-sm">
    <RouterLink
      :to="orderRoute(customer.last_order_contact.order)"
      class="font-medium text-ink-gray-6 hover:underline"
    >
      {{ __('From order {0}', [customer.last_order_contact.order]) }}
    </RouterLink>
    <p v-if="customer.last_order_contact.email" class="break-all">{{ customer.last_order_contact.email }}</p>
    <a v-if="customer.last_order_contact.phone" :href="'tel:' + customer.last_order_contact.phone" class="block tabular-nums">
      {{ customer.last_order_contact.phone }}
    </a>
  </div>
  <p v-else-if="!inline" class="text-sm text-ink-gray-6">{{ __('No contact details on file.') }}</p>
</template>

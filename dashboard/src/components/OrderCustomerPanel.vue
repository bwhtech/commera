<script setup>
/**
 * Who the order is for. It rides the right rail on desktop and stacks under
 * the items on a phone, so the same sections have to render twice.
 */
import { Avatar, Badge } from 'frappe-ui'
import { initialOf } from '../data/format'
import { customerRoute } from '../ia/routes'
import { emailCustomer } from '../data/recordEmail'

defineProps({
  order: { type: Object, required: true },
})
</script>

<template>
  <div class="divide-y divide-outline-gray-1">
    <section class="px-4 py-4">
      <p class="text-sm text-ink-gray-5">{{ __('Customer') }}</p>
      <router-link :to="customerRoute(order.customer_id)" class="mt-2 flex items-center gap-2.5">
        <Avatar :label="order.customer" size="md">
          <span class="flex size-full items-center justify-center">{{ initialOf(order.customer) }}</span>
        </Avatar>
        <div class="min-w-0">
          <p class="truncate text-base text-ink-gray-8">{{ order.customer }}</p>
          <p v-if="order.phone" class="truncate text-sm text-ink-gray-5">{{ order.phone }}</p>
        </div>
      </router-link>
      <button
        v-if="order.email"
        type="button"
        class="mt-3 flex max-w-full items-center gap-1.5 rounded text-sm text-ink-blue-link hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
        :title="__('Email {0}', [order.email])"
        @click="emailCustomer('Sales Order', order.name, order.email)"
      >
        <span class="lucide-mail size-3.5 shrink-0" aria-hidden="true" />
        <span class="truncate">{{ order.email }}</span>
      </button>
    </section>

    <section class="px-4 py-4">
      <p class="text-sm text-ink-gray-5">{{ __('Shipping address') }}</p>
      <p class="mt-1.5 whitespace-pre-line text-p-base text-ink-gray-7">
        {{ order.shipping_address || __('No shipping address on file.') }}
      </p>
    </section>

    <section class="px-4 py-4">
      <p class="text-sm text-ink-gray-5">{{ __('Tags') }}</p>
      <div class="mt-1.5 flex flex-wrap gap-1.5">
        <Badge v-for="tag in order.tags" :key="tag" :label="tag" variant="subtle" />
        <span v-if="!order.tags.length" class="text-sm text-ink-gray-5">{{ __('None') }}</span>
      </div>
    </section>

  </div>
</template>

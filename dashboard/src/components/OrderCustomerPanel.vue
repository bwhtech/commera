<script setup>
/**
 * Who the order is for and where it goes. It rides the right rail on wide screens and sits in the main
 * column on narrower ones (`stacked`), where its sections share a row from sm.
 */
import { computed } from 'vue'
import { Avatar, Badge, Button, toast } from 'frappe-ui'
import { useClipboard } from '@vueuse/core'
import { initialOf, money } from '../data/format'
import { customerRoute } from '../ia/routes'
import { emailCustomer } from '../data/recordEmail'
import { __ } from '../data/translation'
import { orderCountLine } from './customer/customerView'

const props = defineProps({
  order: { type: Object, required: true },
  stacked: { type: Boolean, default: false },
})

// For pasting into a courier's booking form.
const { copy, isSupported: canCopy } = useClipboard({ legacy: true })
async function copyAddress() {
  await copy(props.order.shipping_address)
  toast.success(__('Address copied'))
}

const addressLines = computed(() =>
  (props.order.shipping_address ?? '').split('\n').map((line) => line.split(/(?<=,)\s+/)),
)

// The Customers list's line, with the amount when there is one: "2 orders · refunded" says why there is none.
function summaryOf(summary) {
  if (!summary?.orders) return ''
  const line = orderCountLine(summary)
  return summary.spent > 0 ? __('{0} · {1} spent', [line, money(summary.spent)]) : line
}
</script>

<template>
  <div :class="stacked ? 'grid divide-y divide-outline-gray-1 sm:grid-cols-2 sm:divide-y-0' : 'divide-y divide-outline-gray-1'">
    <section class="min-w-0 px-4 py-4">
      <p class="text-sm text-ink-gray-6">{{ __('Customer') }}</p>
      <router-link
        :to="customerRoute(order.customer_id)"
        class="group mt-2 flex items-center gap-2.5 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      >
        <Avatar :label="order.customer" size="md">
          <span class="flex size-full items-center justify-center">{{ initialOf(order.customer) }}</span>
        </Avatar>
        <div class="min-w-0">
          <p class="truncate text-base text-ink-gray-8 group-hover:underline">{{ order.customer }}</p>
          <p v-if="summaryOf(order.customer_summary)" class="truncate text-sm text-ink-gray-6 tabular-nums">
            {{ summaryOf(order.customer_summary) }}
          </p>
        </div>
      </router-link>
      <div class="mt-3 space-y-1.5">
        <button
          v-if="order.email"
          type="button"
          class="flex max-w-full items-center gap-1.5 rounded text-sm text-ink-blue-link hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
          :title="__('Email {0}', [order.email])"
          @click="emailCustomer('Sales Order', order.name, order.email)"
        >
          <span class="lucide-mail size-3.5 shrink-0" aria-hidden="true" />
          <span class="truncate">{{ order.email }}</span>
        </button>
        <a
          v-if="order.phone"
          :href="`tel:${order.phone}`"
          class="flex max-w-full items-center gap-1.5 rounded text-sm text-ink-gray-7 hover:text-ink-gray-9 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
          :title="__('Call {0}', [order.phone])"
        >
          <span class="lucide-phone size-3.5 shrink-0" aria-hidden="true" />
          <span class="truncate tabular-nums">{{ order.phone }}</span>
        </a>
      </div>
    </section>

    <section class="min-w-0 px-4 py-4" :class="{ 'sm:border-s sm:border-outline-gray-1': stacked }">
      <div class="flex h-5 items-center justify-between gap-2">
        <p class="text-sm text-ink-gray-6">{{ __('Shipping address') }}</p>
        <Button
          v-if="canCopy && order.shipping_address"
          class="-me-1.5"
          variant="ghost"
          size="sm"
          icon="lucide-copy"
          :label="__('Copy address')"
          :tooltip="__('Copy address')"
          @click="copyAddress"
        />
      </div>
      <!-- One part per line, as Customer detail shows it. Each comma part wraps as a whole, so "C-Scheme"
           never splits at its hyphen in the rail. -->
      <p v-if="order.shipping_address" class="mt-1.5 break-words text-p-base text-ink-gray-7">
        <span v-for="(line, index) in addressLines" :key="index" class="block">
          <template v-for="(part, partIndex) in line" :key="partIndex">
            <span class="inline-block max-w-full">{{ part }}</span>{{ partIndex < line.length - 1 ? ' ' : '' }}
          </template>
        </span>
      </p>
      <p v-else class="mt-1.5 text-p-base text-ink-gray-7">{{ __('No shipping address on file.') }}</p>
    </section>

    <!-- Tags are read-only here, so an order without any has nothing to show. -->
    <section v-if="order.tags.length" class="min-w-0 px-4 py-4" :class="{ 'sm:col-span-2 sm:border-t sm:border-outline-gray-1': stacked }">
      <p class="text-sm text-ink-gray-6">{{ __('Tags') }}</p>
      <div class="mt-1.5 flex flex-wrap gap-1.5">
        <Badge v-for="tag in order.tags" :key="tag" :label="tag" variant="subtle" />
      </div>
    </section>
  </div>
</template>

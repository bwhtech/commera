<script setup>
/**
 * How to reach the customer and what the team knows about them. It rides the right rail on wide
 * screens and sits under the stats on narrower ones (`stacked`), where its sections share a row from sm.
 */
import { computed } from 'vue'
import { Badge } from 'frappe-ui'
import { emailCustomer } from '../../data/recordEmail'
import { longDate } from '../../data/format'
import { __ } from '../../data/translation'
import CustomerNote from './CustomerNote.vue'
import { factsOf } from './customerView'

const props = defineProps({
  customer: { type: Object, required: true },
  stacked: { type: Boolean, default: false },
})
defineEmits(['note-saved'])

const facts = computed(() => factsOf(props.customer, longDate))
const hasContact = computed(() => Boolean(props.customer.email || props.customer.phone))
const sectionClass = 'min-w-0 px-4 py-4'
</script>

<template>
  <div :class="stacked ? 'grid divide-y divide-outline-gray-1 sm:grid-cols-2 sm:divide-y-0' : 'divide-y divide-outline-gray-1'">
    <section :class="sectionClass">
      <p class="text-sm text-ink-gray-6">{{ __('Contact') }}</p>
      <div v-if="hasContact" class="mt-2 space-y-1.5">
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
      <p v-else class="mt-1.5 text-sm text-ink-gray-6">{{ __('No contact details on file.') }}</p>
    </section>

    <section :class="[sectionClass, { 'sm:border-s sm:border-outline-gray-1': stacked }]">
      <p class="text-sm text-ink-gray-6">{{ __('Default address') }}</p>
      <p class="mt-1.5 whitespace-pre-line break-words text-p-base text-ink-gray-7">
        {{ customer.address || __('No address on file.') }}
      </p>
    </section>

    <div :class="[sectionClass, { 'sm:col-span-2 sm:border-t sm:border-outline-gray-1': stacked }]">
      <CustomerNote :customer="customer.id" :note="customer.note" @saved="$emit('note-saved', $event)" />
    </div>

    <section v-if="facts.length" :class="[sectionClass, { 'sm:col-span-2 sm:border-t sm:border-outline-gray-1': stacked }]">
      <p class="text-sm text-ink-gray-6">{{ __('At a glance') }}</p>
      <dl class="mt-2 space-y-1.5" :class="{ 'sm:grid sm:grid-cols-2 sm:gap-x-6 sm:space-y-0 sm:gap-y-1.5': stacked }">
        <div v-for="fact in facts" :key="fact.label" class="flex items-baseline justify-between gap-3 text-sm">
          <dt class="shrink-0 text-ink-gray-6">{{ fact.label }}</dt>
          <dd class="min-w-0 truncate text-end text-ink-gray-8 tabular-nums" :class="{ capitalize: fact.capitalize }">
            {{ fact.value }}
          </dd>
        </div>
      </dl>
    </section>

    <!-- Tags are set from Desk, so a customer without any has nothing to show here. -->
    <section v-if="customer.tags?.length" :class="[sectionClass, { 'sm:col-span-2 sm:border-t sm:border-outline-gray-1': stacked }]">
      <p class="text-sm text-ink-gray-6">{{ __('Tags') }}</p>
      <div class="mt-1.5 flex flex-wrap gap-1.5">
        <Badge v-for="tag in customer.tags" :key="tag" :label="tag" variant="subtle" />
      </div>
    </section>
  </div>
</template>

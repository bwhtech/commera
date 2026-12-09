<script setup>
/**
 * How to reach the customer and what the team knows about them. It rides the right rail on wide
 * screens; narrower ones stack it in the main column (`stacked`) without Contact, with the address and
 * the note side by side from sm. A phone splits it in two with `part`: the note, or the rest.
 */
import { computed } from 'vue'
import { Badge } from 'frappe-ui'
import { longDate } from '../../data/format'
import { __ } from '../../data/translation'
import CustomerContact from './CustomerContact.vue'
import CustomerNote from './CustomerNote.vue'
import { factsOf } from './customerView'

const props = defineProps({
  customer: { type: Object, required: true },
  stacked: { type: Boolean, default: false },
  part: { type: String, default: 'all', validator: (value) => ['all', 'note', 'details'].includes(value) },
})
defineEmits(['note-saved'])

const facts = computed(() => factsOf(props.customer, longDate))
const sectionClass = 'min-w-0 px-4 py-4'
const showsNote = computed(() => props.part !== 'details')
const showsDetails = computed(() => props.part !== 'note')
</script>

<template>
  <div :class="stacked ? 'grid divide-y divide-outline-gray-1 sm:grid-cols-2 sm:divide-y-0' : 'divide-y divide-outline-gray-1'">
    <!-- Stacked, the page shows the contact row under the customer's name instead. -->
    <section v-if="!stacked" :class="sectionClass">
      <p class="text-sm text-ink-gray-6">{{ __('Contact') }}</p>
      <CustomerContact class="mt-2" :customer="customer" />
    </section>

    <section v-if="showsDetails" :class="sectionClass">
      <p class="text-sm text-ink-gray-6">{{ __('Default address') }}</p>
      <p class="mt-1.5 whitespace-pre-line break-words text-pretty text-p-base text-ink-gray-7">
        {{ customer.address || __('No address on file.') }}
      </p>
    </section>

    <div v-if="showsNote" :class="[sectionClass, { 'sm:border-s sm:border-outline-gray-1': stacked }]">
      <CustomerNote :customer="customer.id" :note="customer.note" @saved="$emit('note-saved', $event)" />
    </div>

    <section v-if="showsDetails && facts.length" :class="[sectionClass, { 'sm:col-span-2 sm:border-t sm:border-outline-gray-1': stacked }]">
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
    <section v-if="showsDetails && customer.tags?.length" :class="[sectionClass, { 'sm:col-span-2 sm:border-t sm:border-outline-gray-1': stacked }]">
      <p class="text-sm text-ink-gray-6">{{ __('Tags') }}</p>
      <div class="mt-1.5 flex flex-wrap gap-1.5">
        <Badge v-for="tag in customer.tags" :key="tag" :label="tag" variant="subtle" />
      </div>
    </section>
  </div>
</template>

<script setup>
import { Badge } from 'frappe-ui'
import IntegrationLogo from '../../integrations/IntegrationLogo.vue'
import { __ } from '../../../data/translation'

defineProps({
  // The plan cards say more than the row here, so it steps back when they show.
  hasPlanCards: { type: Boolean, default: false },
})
</script>

<template>
  <section>
    <h3 class="text-base font-semibold text-ink-gray-9">{{ hasPlanCards ? __('Sales channels') : __('Coming soon') }}</h3>
    <ul class="mt-1 divide-y divide-outline-gray-1">
      <li class="flex items-center gap-4 py-3.5">
        <IntegrationLogo slug="amazon" label="Amazon" />
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
            <p class="text-base font-medium text-ink-gray-8">Amazon Seller Central</p>
            <Badge v-if="hasPlanCards" :label="__('Coming soon')" theme="gray" variant="subtle" />
          </div>
          <p class="mt-1 text-base leading-5 text-ink-gray-6">
            {{ __('Sell your products on Amazon and manage the orders in Commera.') }}
          </p>
        </div>
      </li>
      <li v-if="!hasPlanCards" class="flex items-center gap-4 py-3.5">
        <span class="grid h-9 w-24 shrink-0 place-items-center rounded-5 border border-outline-gray-2" aria-hidden="true">
          <span class="lucide-trending-up size-4 text-ink-gray-7" />
        </span>
        <div class="min-w-0 flex-1">
          <p class="text-base font-medium text-ink-gray-8">{{ __('Higher plans') }}</p>
          <p class="mt-1 text-base leading-5 text-ink-gray-6">
            {{ __('Larger monthly limits, and WhatsApp messages to your customers.') }}
          </p>
        </div>
      </li>
    </ul>
  </section>
</template>

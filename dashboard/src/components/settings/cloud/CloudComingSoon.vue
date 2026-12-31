<script setup>
import { computed } from 'vue'
import { SettingsRow } from 'frappe-ui'
import IntegrationLogo from '../../integrations/IntegrationLogo.vue'
import { comparePlans } from '../../../data/cloudPlan'
import { __ } from '../../../data/translation'

const props = defineProps({
  // Null for a store with no plan to compare: not connected, or refused.
  plan: { type: Object, default: null },
})

const columns = computed(() => (props.plan?.higher_plans?.length ? [props.plan, ...props.plan.higher_plans] : []))
const rows = computed(() => comparePlans(columns.value))
</script>

<template>
  <section>
    <h3 class="text-base font-semibold text-ink-gray-9">{{ __('Coming soon') }}</h3>
    <div class="mt-1 divide-y divide-outline-gray-1">
      <div class="pb-1">
        <SettingsRow
          :title="__('Higher plans')"
          :description="__('Higher limits and WhatsApp messages to your customers.')"
        />

        <table v-if="rows.length" class="w-full text-base">
          <thead>
            <tr class="text-sm text-ink-gray-6">
              <th scope="col" class="p-0 pb-1.5 text-start font-normal">{{ __('Monthly limits') }}</th>
              <th
                v-for="(column, index) in columns"
                :key="index"
                scope="col"
                class="w-16 p-0 pb-1.5 text-end last:w-[4.75rem] sm:w-24 sm:last:w-24"
                :class="index ? 'font-medium text-ink-gray-8' : 'max-sm:w-10 font-normal'"
              >
                {{ column.name }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.key" class="border-t border-outline-gray-1 align-baseline">
              <th scope="row" class="py-2 pe-2 ps-0 text-start font-normal leading-5 text-ink-gray-6">{{ row.label }}</th>
              <td v-for="(limit, index) in row.limits" :key="index" class="px-0 py-2 text-end leading-5 tabular-nums"
                :class="index ? 'text-ink-gray-8' : 'text-ink-gray-6'">
                {{ limit ?? '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <SettingsRow
        title="Amazon Seller Central"
        :description="__('Sell on Amazon and manage the orders in Commera.')"
      >
        <IntegrationLogo slug="amazon" label="Amazon" size="sm" />
      </SettingsRow>
    </div>
  </section>
</template>

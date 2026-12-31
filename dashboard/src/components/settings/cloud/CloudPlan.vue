<script setup>
import { computed } from 'vue'
import { Alert, Badge, Progress, Skeleton } from 'frappe-ui'
import { describeService } from '../../../data/cloudPlan'
import { errorMessage } from '../../../data/errors'
import { shortDate } from '../../../data/format'
import { __ } from '../../../data/translation'

const props = defineProps({
  // Null until Commera Cloud answers.
  plan: { type: Object, default: null },
  team: { type: String, default: '' },
  error: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['retry'])

const services = computed(() => (props.plan?.services ?? []).map(describeService))
const higherPlans = computed(() =>
  (props.plan?.higher_plans ?? []).map((plan) => ({ ...plan, services: plan.services.map(describeService) })),
)
const retryAction = computed(() => ({
  label: __('Try again'),
  loading: props.loading,
  onClick: () => emit('retry'),
}))
</script>

<template>
  <Alert
    v-if="error && !plan"
    theme="red"
    :title="__('Could not load your plan')"
    :description="errorMessage(error)"
    :primary-action="retryAction"
  />

  <template v-else>
    <Alert
      v-if="plan?.access === 'pending'"
      theme="blue"
      icon="lucide-clock"
      :title="__('Waiting for approval')"
      :description="__('We review each new self-hosted team. Services start for {0} once we approve it, with nothing more to set up.', [team])"
    />

    <section class="overflow-hidden rounded-7 border border-outline-gray-2" :aria-busy="!plan">
      <div class="flex items-end justify-between gap-4 bg-surface-gray-1 px-5 py-4">
        <div>
          <p class="text-sm text-ink-gray-6">{{ __('Current plan') }}</p>
          <h3 v-if="plan" class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ plan.name }}</h3>
          <Skeleton v-else class="mt-1 h-7 w-16 rounded-4" />
        </div>
        <p v-if="plan" class="pb-0.5 text-sm text-ink-gray-6">
          {{ __('Limits reset on {0}', [shortDate(plan.resets_on)]) }}
        </p>
      </div>

      <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1 px-5">
        <li v-for="service in services" :key="service.key" class="flex gap-3 py-4">
          <span :class="[service.icon, 'mt-0.5 size-4 shrink-0 text-ink-gray-6']" aria-hidden="true" />
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
                <p class="text-base font-medium text-ink-gray-8">{{ service.label }}</p>
                <Badge v-if="service.comingSoon" :label="__('Coming soon')" theme="gray" variant="subtle" />
              </div>
              <p
                class="text-base tabular-nums"
                :class="service.isNearLimit ? 'text-ink-amber-8' : 'text-ink-gray-6'"
              >
                {{ service.comingSoon ? service.allowance : service.usage }}
              </p>
            </div>
            <template v-if="!service.comingSoon">
              <p class="mt-1 text-base leading-5 text-ink-gray-6">{{ service.description }}</p>
              <Progress class="mt-3" size="md" :value="service.percent" :aria-label="service.label" />
            </template>
          </div>
        </li>
        <li v-if="!plan" class="py-4" aria-hidden="true">
          <Skeleton class="h-4 w-40 rounded-4" />
          <Skeleton class="mt-2 h-4 w-72 max-w-full rounded-4" />
          <Skeleton class="mt-3 h-1 w-full rounded-4" />
        </li>
      </ul>
    </section>

    <section v-if="higherPlans.length">
      <div class="flex items-center gap-2">
        <h3 class="text-base font-semibold text-ink-gray-9">{{ __('Higher plans') }}</h3>
        <Badge :label="__('Coming soon')" theme="gray" variant="subtle" />
      </div>
      <p class="mt-1 text-base text-ink-gray-6">{{ __('More room as your store grows. You stay on your current plan until you choose one.') }}</p>

      <ul class="mt-3 grid gap-3 sm:grid-cols-2">
        <li v-for="higher in higherPlans" :key="higher.code" class="rounded-6 border border-outline-gray-2 p-4">
          <h4 class="text-lg font-semibold text-ink-gray-8">{{ higher.name }}</h4>
          <dl class="mt-3 flex flex-col gap-3">
            <div v-for="service in higher.services" :key="service.key">
              <dt class="text-sm text-ink-gray-6">{{ service.label }}</dt>
              <dd class="mt-0.5 text-base font-medium tabular-nums text-ink-gray-8">{{ service.allowance }}</dd>
            </div>
          </dl>
        </li>
      </ul>
    </section>
  </template>
</template>

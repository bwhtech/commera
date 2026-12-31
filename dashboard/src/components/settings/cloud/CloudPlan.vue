<script setup>
import { computed } from 'vue'
import { Button, Progress, Skeleton } from 'frappe-ui'
import CloudConnection from './CloudConnection.vue'
import CloudRow from './CloudRow.vue'
import { describeService } from '../../../data/cloudPlan'
import { errorMessage } from '../../../data/errors'
import { shortDate } from '../../../data/format'
import { __ } from '../../../data/translation'

const props = defineProps({
  // Null until the store answers.
  connection: { type: Object, default: null },
  // Null until Commera Cloud answers.
  plan: { type: Object, default: null },
  error: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})

defineEmits(['retry', 'disconnected'])

const hasFailed = computed(() => Boolean(props.error && !props.plan))
const isPending = computed(() => props.plan?.access === 'pending')
const resetDate = computed(() => (props.plan ? shortDate(props.plan.resets_on).replaceAll(' ', '\u00a0') : ''))
// The comparison below holds the limits of a service that Commera cannot use yet.
const services = computed(() => (props.plan?.services ?? []).map(describeService).filter((service) => !service.comingSoon))
const isAnyAtLimit = computed(() => !isPending.value && services.value.some((service) => service.isAtLimit))

function describe(service) {
  if (isPending.value || !service.isNearLimit) return service.description
  if (service.isAtLimit) return __('Limit reached. Alerts start again on {0}.', [resetDate.value])
  return __('Near the limit. Alerts pause at {0}.', [service.limit])
}

function usageTone(service) {
  if (isPending.value || !service.isNearLimit) return 'text-ink-gray-8'
  return service.isAtLimit ? 'text-ink-red-7' : 'text-ink-amber-8'
}
</script>

<template>
  <section class="rounded-7 border border-outline-gray-2" :aria-busy="!plan && !hasFailed">
    <!-- As tall in every state, so nothing under it moves when the answer lands. -->
    <div class="px-5 py-4 outline-none" role="group" tabindex="-1" :data-cloud-notice="(plan && !isPending) || undefined">
      <!-- The skeleton lies over the hidden words, so it has their exact size. -->
      <p class="relative w-fit text-sm text-ink-gray-6">
        <span :class="{ invisible: !connection }">{{ __('Current plan') }}</span>
        <Skeleton v-if="!connection" class="absolute inset-0 rounded-4" />
      </p>
      <div class="mt-1 flex h-[1.625rem] items-end justify-between gap-4">
        <h3 v-if="plan" class="cloud-arrive text-2xl font-semibold text-ink-gray-9">{{ plan.name }}</h3>
        <p v-else-if="hasFailed" class="cloud-arrive self-center text-base text-ink-gray-6">{{ __('Unavailable') }}</p>
        <Skeleton v-else class="h-full w-16 rounded-4" />
        <!-- At the limit, the service row gives this date with its reason. -->
        <p v-if="plan && !isPending && !isAnyAtLimit" class="cloud-arrive shrink-0 pb-0.5 text-sm text-ink-gray-6">
          {{ __('Limits reset on {0}', [resetDate]) }}
        </p>
      </div>
    </div>

    <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1 px-5">
      <CloudRow
        v-if="hasFailed"
        role="alert"
        data-cloud-focus
        class="cloud-arrive"
        icon="lucide-circle-alert"
        icon-class="text-ink-red-7"
        :title="__('Could not load your plan')"
        :description="errorMessage(error)"
      >
        <!-- The spinner takes the place of the icon, so a tap does not move the words beside it. -->
        <template #end>
          <Button class="touch-target" icon-left="lucide-refresh-cw" :label="__('Try again')" :loading="loading" @click="$emit('retry')" />
        </template>
      </CloudRow>

      <template v-else-if="plan">
        <CloudRow
          v-if="isPending"
          data-cloud-notice
          class="cloud-arrive outline-none"
          tabindex="-1"
          icon="lucide-clock"
          icon-class="text-ink-blue-6"
          :title="__('Waiting for approval')"
          :description="__('We are reviewing your business. Alerts start once we approve it, with nothing more to set up.')"
        />
        <CloudRow
          v-for="service in services"
          :key="service.key"
          class="cloud-arrive"
          :icon="service.icon"
          :title="service.label"
          :description="describe(service)"
        >
          <template #end>
            <p class="py-2 text-base tabular-nums" :class="usageTone(service)">
              {{ isPending ? service.allowance : service.usage }}
            </p>
          </template>
          <!-- The count above says the same in words. -->
          <Progress
            v-if="!isPending"
            class="usage-bar mt-3"
            :class="{
              'is-unused': !service.percent,
              'is-near-limit': service.isNearLimit && !service.isAtLimit,
              'is-at-limit': service.isAtLimit,
            }"
            size="md"
            :value="service.percent"
            aria-hidden="true"
          />
        </CloudRow>
      </template>

      <template v-else>
        <li class="flex gap-3 py-4" aria-hidden="true">
          <Skeleton class="size-4 shrink-0 rounded-4" />
          <div class="min-w-0 flex-1">
            <Skeleton class="h-4 w-32 rounded-4" />
            <Skeleton class="mt-1.5 h-4 w-72 max-w-full rounded-4" />
            <Skeleton class="mt-1 h-4 w-40 rounded-4 sm:hidden" />
            <Skeleton class="mt-3.5 h-1 w-full rounded-4" />
          </div>
        </li>
        <li class="flex gap-3 py-4" aria-hidden="true">
          <Skeleton class="size-4 shrink-0 rounded-4" />
          <div class="min-w-0 flex-1">
            <Skeleton class="h-4 w-32 rounded-4" />
            <Skeleton class="mt-1.5 h-4 w-48 rounded-4" />
          </div>
        </li>
      </template>

      <!-- Last, and only once the rows above are known, so Disconnect never moves under a finger. -->
      <CloudConnection
        v-if="plan || hasFailed"
        :key="hasFailed"
        class="cloud-arrive"
        :connection="connection"
        @disconnected="$emit('disconnected')"
      />
    </ul>
  </section>
</template>

<style scoped>
.usage-bar.is-unused :deep([role='progressbar'] > *) {
  visibility: hidden;
}

.usage-bar.is-near-limit :deep([role='progressbar'] > *) {
  @apply bg-surface-amber-7;
}

.usage-bar.is-at-limit :deep([role='progressbar'] > *) {
  @apply bg-surface-red-7;
}

/* frappe-ui fills the bar in 660 ms, long after the rest of the card is still. */
.usage-bar :deep([role='progressbar'] > *) {
  @apply duration-300 ease-out-strong;
}

/* The bar fills as it arrives. frappe-ui sets the offset inline, so only !important beats it here. */
@starting-style {
  .usage-bar :deep([role='progressbar'] > *) {
    transform: translateX(-100%) !important;
  }
}
</style>

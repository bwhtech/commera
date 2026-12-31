<script setup>
import { Badge } from 'frappe-ui'
import commeraLogo from '../../../assets/commera.svg'
import { FEATURES } from '../../../data/cloudPlan'
import { __ } from '../../../data/translation'
</script>

<template>
  <!-- On a phone each feature is a row with an icon, so the button under them stays in the first screen. -->
  <ul class="grid gap-4 sm:grid-cols-3">
    <li v-for="feature in FEATURES" :key="feature.key" class="flex gap-3 sm:flex-col">
      <span class="flex size-9 shrink-0 items-center justify-center rounded-5 bg-surface-gray-2 sm:hidden" aria-hidden="true">
        <span :class="[feature.icon, 'size-4 text-ink-gray-8']" />
      </span>

      <div class="hidden h-28 flex-col justify-center gap-1.5 rounded-5 bg-surface-gray-2 p-3 text-xs leading-4 sm:flex" aria-hidden="true">
        <div v-if="feature.key === 'push'" class="relative">
          <div class="absolute inset-x-2 -bottom-1.5 h-6 rounded-5 bg-surface-base opacity-60 shadow-sm" />
          <div class="relative flex items-center gap-2 rounded-5 bg-surface-base p-2 shadow-sm">
            <img :src="commeraLogo" alt="" class="size-7 shrink-0" />
            <div class="min-w-0">
              <p class="truncate font-medium text-ink-gray-9">{{ __('New order') }}</p>
              <p class="truncate text-ink-gray-6">{{ __('2 items, paid') }}</p>
            </div>
          </div>
        </div>

        <p v-else-if="feature.key === 'whatsapp_messages'" class="bubble-out">
          {{ __('Your order is on its way.') }}
          <span class="lucide-check-check inline-block size-3.5 align-text-bottom text-ink-blue-6" />
        </p>

        <p v-else class="bubble-in">{{ __('{0} is your sign-in code.', ['482193']) }}</p>
      </div>

      <div class="flex min-w-0 flex-1 flex-col">
        <h3 class="text-base font-medium text-ink-gray-9">{{ feature.label }}</h3>
        <p class="mt-1 text-pretty text-base leading-5 text-ink-gray-6">{{ feature.description }}</p>
        <!-- At the foot of the column, so the badges line up under texts of any length. -->
        <div v-if="feature.comingSoon" class="mt-auto pt-2"><Badge :label="__('Coming soon')" /></div>
      </div>
    </li>
  </ul>
</template>

<style scoped>
.bubble-in,
.bubble-out {
  @apply max-w-[90%] rounded-5 px-2.5 py-1.5 text-ink-gray-9 shadow-sm;
}

.bubble-in {
  @apply self-start rounded-ss-1 bg-surface-base;
}

.bubble-out {
  @apply self-end rounded-ee-1 bg-surface-green-3;
}
</style>

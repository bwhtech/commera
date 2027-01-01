<script setup>
import { computed } from 'vue'
import { Badge, Progress } from 'frappe-ui'
import { count } from '../../data/format'
import { __ } from '../../data/translation'

const props = defineProps({
  release: { type: Object, required: true },
  progress: { type: Number, required: true },
  still: Boolean,
})

// The same clock drives the examples and the progress bar, including pause and replay.
const time = computed(() => props.still ? 1 : props.progress)
const changed = computed(() => time.value >= 0.35)
const settled = computed(() => time.value >= 0.68)
const funnel = [
  { label: __('Viewed'), value: 7617 },
  { label: __('Added'), value: 2048 },
  { label: __('Checkout', null, 'Storefront checkout'), value: 836 },
  { label: __('Bought'), value: 472 },
]
</script>

<template>
  <div
    v-if="release.demo === 'gift'"
    aria-hidden="true"
    class="absolute inset-0 grid place-items-center"
  >
    <div class="relative mb-6 w-[78%] max-w-72">
      <div class="absolute inset-0 -rotate-6 rounded-7 border border-outline-alpha-gray-1 bg-surface-base shadow-md" />
      <div
        class="relative flex aspect-[1.93] flex-col justify-between overflow-hidden rounded-7 bg-gradient-to-br from-gray-700 to-gray-950 p-4 text-white ring-1 ring-outline-alpha-gray-2 shadow-lg sm:p-5"
      >
        <svg viewBox="0 0 288 150" fill="none" stroke="currentColor" class="absolute inset-0 size-full opacity-20">
          <circle v-for="n in 6" :key="n" cx="265" cy="18" :r="32 + n * 16" />
        </svg>
        <div class="relative flex items-center gap-2 text-lg-semibold">
          <span class="lucide-gift size-5" />{{ __('Gift card') }}
        </div>
        <div dir="ltr" class="relative flex items-end justify-between gap-2">
          <span class="text-[2rem] font-semibold leading-none tracking-tight">$100</span>
          <span class="text-base-medium tracking-wider">•••• X4NJ</span>
        </div>
      </div>
      <div
        class="absolute -bottom-7 end-0 flex w-max max-w-[110%] items-center gap-2 rounded-6 bg-surface-base px-3 py-2.5 text-base-medium text-ink-gray-9 shadow-lg ring-1 ring-outline-alpha-gray-1 transition-transform duration-200 ease-out-strong motion-reduce:transition-none sm:-end-[9%]"
        :class="changed ? 'translate-y-0' : 'translate-y-1'"
      >
        <span :class="changed ? 'lucide-circle-check' : 'lucide-clock'" class="size-4 text-ink-gray-7" />
        <span v-if="settled">{{ __('Remaining balance') }} <bdi>$75</bdi></span>
        <span v-else>{{ changed ? __('Delivered') : __('Scheduled') }} · Lena Park</span>
      </div>
    </div>
  </div>
  <div
    v-else-if="release.demo === 'stock'"
    aria-hidden="true"
    class="absolute inset-0 grid place-items-center px-3"
  >
    <div class="w-full max-w-[23rem] rounded-7 bg-surface-base p-3 shadow-lg sm:p-4 ring-1 ring-outline-alpha-gray-1">
      <div class="mb-2 sm:mb-3 flex items-center gap-2 text-lg-semibold text-ink-gray-9">
        <span class="lucide-shirt size-5" />{{ __('Low-stock level') }}
      </div>
      <div class="grid grid-cols-[1fr_auto_1fr] items-center gap-x-1 gap-y-2 sm:gap-x-3 text-center text-base text-ink-gray-8">
        <span class="text-start text-sm text-ink-gray-6">{{ __('Size') }}</span>
        <span class="text-sm text-ink-gray-6">{{ __('Available') }}</span>
        <span class="text-end text-sm text-ink-gray-6">{{ __('Low at') }}</span>
        <template v-for="(size, i) in ['S', 'M', 'L']" :key="size">
          <span class="flex items-center gap-2 text-start font-medium">
            {{ size }}
            <Badge
              v-if="i === 1"
              :label="__('Low stock')"
              class="transition-opacity duration-150 ease-out-strong motion-reduce:transition-none"
              :class="{ 'opacity-0': !changed }"
            />
          </span>
          <span :class="{ 'font-semibold text-ink-gray-9': i === 1 && changed }">{{ [18, 9, 12][i] }}</span>
          <span
            class="w-14 justify-self-end rounded-4 bg-surface-gray-2 py-1 sm:py-1.5"
            :class="{
              'ring-2 ring-outline-gray-4': i === 1 && (!settled || still),
              'font-semibold text-ink-gray-9': i === 1 && changed,
            }"
          >
            {{ i === 1 && changed ? 10 : 3 }}
          </span>
        </template>
      </div>
    </div>
  </div>
  <div
    v-else-if="release.demo === 'funnel'"
    aria-hidden="true"
    class="absolute inset-0 grid place-items-center px-4"
  >
    <div class="w-full max-w-[23rem] space-y-2.5 sm:space-y-3 rounded-7 bg-surface-base p-3 sm:p-5 shadow-lg ring-1 ring-outline-alpha-gray-1">
      <div class="text-lg-semibold text-ink-gray-9">{{ __('Checkout funnel') }}</div>
      <div class="grid grid-cols-[auto_1fr_auto] items-center gap-x-3 gap-y-2.5 text-base text-ink-gray-7 sm:gap-x-4 sm:gap-y-3">
        <template v-for="(stage, i) in funnel" :key="stage.label">
          <span>{{ stage.label }}</span>
          <Progress
            class="[&_[role=progressbar]]:bg-surface-gray-2 [&_[role=progressbar]>div]:bg-surface-gray-8 [&_[role=progressbar]]:!rounded-[3px] [&_[role=progressbar]>div]:rounded-[3px] [&_[role=progressbar]>div]:duration-300 [&_[role=progressbar]>div]:ease-out-strong"
            size="lg"
            :value="time >= i * 0.08 ? 100 * stage.value / funnel[0].value : 0"
          />
          <span class="text-end font-medium tabular-nums">{{ count(stage.value) }}</span>
        </template>
      </div>
    </div>
  </div>
  <img v-else-if="release.image" :src="release.image.src" alt="" class="absolute inset-0 size-full object-contain" />
  <span v-else class="lucide-megaphone size-12 text-ink-gray-5" aria-hidden="true" />
</template>

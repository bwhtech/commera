<script setup>
import { computed } from 'vue'
import { shortDate } from '../data/format'
import { __ } from '../data/translation'
import { ORDER_STEP_ICONS } from '../data/orderSteps'

/** Where the order has got, from describe_progress: a reached step shows its date. A partly shipped
 *  order names its current step "Partly shipped" and counts the units that went out. */
const props = defineProps({
  progress: { type: Array, required: true },
  partShipped: { type: Object, default: null },
})

// A terminal step (cancelled/returned) reads as its own state, on top of done/current/upcoming.
const TERMINAL_KEYS = ['cancelled', 'returned']

const steps = computed(() =>
  props.progress.map((step) => ({
    ...step,
    ...partShippedWords(step),
    icon: ORDER_STEP_ICONS[step.key] ?? 'lucide-circle',
    caption: captionFor(step),
    tone: TERMINAL_KEYS.includes(step.key) && step.state === 'current' ? step.key : step.state,
  })),
)

function partShippedWords(step) {
  if (!props.partShipped || step.state !== 'current') return {}
  const { shipped, total } = props.partShipped
  return { label: __('Partly shipped'), units: __('{0} of {1} units', [shipped, total]) }
}

function captionFor(step) {
  return step.state !== 'upcoming' && step.at ? shortDate(step.at) : ''
}

const current = computed(() => steps.value.find((step) => step.state === 'current'))

// The surface/ink pairs Avatar uses for a letter: a step reads as a state, not as a button.
const DOT = {
  done: 'bg-surface-green-2 text-ink-green-7',
  current: 'bg-surface-blue-2 text-ink-blue-7',
  upcoming: 'bg-surface-gray-2 text-ink-gray-5',
  cancelled: 'bg-surface-red-2 text-ink-red-7',
  returned: 'bg-surface-gray-2 text-ink-gray-7',
}

const LABEL = {
  done: 'text-ink-gray-8',
  current: 'text-ink-gray-9',
  upcoming: 'text-ink-gray-6',
  cancelled: 'text-ink-red-7',
  returned: 'text-ink-gray-8',
}

// A connector is filled up to the last step the order actually reached.
const REACHED = ['done', 'current', 'cancelled', 'returned']
const reached = (step) => Boolean(step) && REACHED.includes(step.tone)
const connectorClass = (step) => (reached(step) ? 'bg-surface-gray-5' : 'bg-surface-gray-3')
</script>

<template>
  <div class="rounded-5 border border-outline-gray-1 px-4 py-4 sm:px-5">
    <!-- Below lg a column is too narrow for a label and its date on one baseline, so only the current
         step is named, under the dots. From lg every step is; the labels' px-1 keeps neighbours apart. -->
    <ol class="flex items-start">
      <li
        v-for="(step, index) in steps"
        :key="step.key"
        class="flex min-w-0 flex-1 flex-col items-center text-center"
        :aria-current="step.state === 'current' ? 'step' : undefined"
      >
        <div class="flex w-full items-center">
          <span
            class="h-px flex-1"
            :class="index === 0 ? 'bg-transparent' : connectorClass(step)"
            aria-hidden="true"
          />
          <span
            class="mx-1.5 grid size-7 shrink-0 place-content-center rounded-full sm:size-8"
            :class="DOT[step.tone]"
          >
            <span :class="[step.tone === 'done' ? 'lucide-check' : step.icon, 'size-4']" aria-hidden="true" />
          </span>
          <span
            class="h-px flex-1"
            :class="index === steps.length - 1 ? 'bg-transparent' : connectorClass(steps[index + 1])"
            aria-hidden="true"
          />
        </div>

        <!-- Wrapping reads better than an ellipsis that hides the word carrying the meaning. -->
        <p class="mt-2 max-w-full text-balance px-1 text-base max-lg:sr-only" :class="LABEL[step.tone]">
          {{ step.label }}
        </p>
        <p v-if="step.caption" class="mt-0.5 max-w-full text-balance px-1 text-sm text-ink-gray-6 tabular-nums max-lg:sr-only">
          {{ step.caption }}
        </p>
        <p v-if="step.units" class="max-w-full text-balance px-1 text-sm text-ink-gray-6 tabular-nums max-lg:sr-only">
          {{ step.units }}
        </p>
      </li>
    </ol>

    <p v-if="current" class="mt-3 text-center text-base lg:hidden" aria-hidden="true">
      <span :class="LABEL[current.tone]">{{ current.label }}</span>
      <span v-if="current.caption" class="text-ink-gray-6 tabular-nums"> · {{ current.caption }}</span>
      <span v-if="current.units" class="text-ink-gray-6 tabular-nums"> · {{ current.units }}</span>
    </p>
  </div>
</template>

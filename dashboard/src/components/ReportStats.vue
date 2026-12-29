<script setup>
import SkeletonText from './SkeletonText.vue'

defineProps({
  stats: { type: Array, required: true },
  compare: { type: Boolean, default: false },
  // First load only — the callers pass `loading && !data`, because a refetch (a new date range)
  // keeps the previous answer on screen and would otherwise blank a populated strip.
  loading: { type: Boolean, default: false },
  // A strip whose notes run long (a customer's order breakdown) keeps two columns until lg.
  wideFrom: { type: String, default: 'sm', validator: (value) => ['sm', 'lg'].includes(value) },
})
</script>

<template>
  <div
    class="grid grid-cols-2 rounded-5 border border-outline-gray-1"
    :class="
      stats.length === 5
        ? 'lg:grid-cols-5 lg:divide-x lg:divide-outline-gray-2 lg:rtl:divide-x-reverse'
        : wideFrom === 'lg'
          ? 'lg:grid-cols-4 lg:divide-x lg:divide-outline-gray-2 lg:rtl:divide-x-reverse'
          : 'sm:grid-cols-4 sm:divide-x sm:divide-outline-gray-2 sm:rtl:divide-x-reverse'
    "
  >
    <div v-for="stat in stats" :key="stat.key ?? stat.label" class="px-4 py-3.5">
      <!-- Match loaded text font sizes so the strip never shrinks when values arrive. -->
      <template v-if="loading">
        <p v-if="stat.label" class="text-sm text-ink-gray-5">{{ stat.label }}</p>
        <SkeletonText v-else class="w-20 text-sm" />
        <SkeletonText class="mt-1 w-24 text-2xl" />
        <div class="mt-1 text-sm" :class="compare && 'max-sm:min-h-[2lh]'"><SkeletonText class="w-32" /></div>
      </template>

      <template v-else>
        <p class="text-sm text-ink-gray-5">{{ stat.label }}</p>
        <p class="mt-1 text-2xl text-ink-gray-9 tabular-nums">{{ stat.value }}</p>

        <!-- Hold two lines on mobile when compare is on so switching ranges does not resize the strip.
             Each <p> repeats text-sm because base styles override inherited line-height. -->
        <div class="mt-1 text-sm" :class="compare && 'max-sm:min-h-[2lh]'">
          <p v-if="compare && stat.delta" class="text-sm" :class="stat.up ? 'text-ink-green-6' : 'text-ink-red-6'">
            {{ __('{0} vs. previous period', [stat.delta]) }}
          </p>
          <!-- A list of notes, such as the parts of an order count, takes one line each. -->
          <template v-else-if="Array.isArray(stat.note)">
            <p v-for="part in stat.note" :key="part" class="text-pretty text-sm text-ink-gray-5">{{ part }}</p>
          </template>
          <p v-else-if="stat.note" class="text-pretty text-sm text-ink-gray-5">{{ stat.note }}</p>
          <p v-else class="text-sm text-ink-gray-4">&nbsp;</p>
          <!-- An optional second fact set apart from the note, such as cancelled orders left out of a count. -->
          <p v-if="stat.subnote" class="mt-1.5 text-pretty text-sm text-ink-gray-5">{{ stat.subnote }}</p>
        </div>
      </template>
    </div>
  </div>
</template>

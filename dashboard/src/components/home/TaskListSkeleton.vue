<script setup>
/**
 * The task list's heading and its first row of cards, while Home's read is in flight.
 *
 * Each card repeats TaskCard's box: the same padding, the h-36 art, a title line, two description
 * lines and the button, so a row stands as tall as the real one. One row only, as many cards as the
 * breakpoint fits: how many tasks are open is unknown until the read lands, and the floor means the
 * list can only grow under the page, never collapse out from under the cursor.
 */
import { Skeleton } from 'frappe-ui'
import SkeletonText from '../SkeletonText.vue'

// The second card shows from `sm` and the third from `lg`, matching the TaskList grid's columns.
const CARDS = ['', 'max-sm:hidden', 'max-lg:hidden']
</script>

<template>
  <div aria-hidden="true">
    <div class="mb-4">
      <SkeletonText class="w-40 text-lg-semibold" />
    </div>
    <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <div
        v-for="visibility in CARDS"
        :key="visibility"
        class="flex flex-col rounded-6 border border-outline-gray-1 p-2 shadow-sm"
        :class="visibility"
      >
        <Skeleton class="h-36 rounded-4" />
        <div class="px-2.5 pb-2.5 pt-3.5">
          <SkeletonText class="w-36 text-lg-semibold" />
          <SkeletonText class="mt-1.5 w-full text-p-sm" />
          <SkeletonText class="w-3/4 text-p-sm" />
          <div class="pt-5">
            <Skeleton class="h-7 w-28 rounded-4" />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

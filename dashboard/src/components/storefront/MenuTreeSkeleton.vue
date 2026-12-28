<script setup>
import { Skeleton } from 'frappe-ui'
import { __ } from '../../data/translation'

const ROWS = [
  { parent: true, label: 'w-28', summary: 'w-20' },
  { parent: false, label: 'w-36', summary: 'w-24' },
  { parent: false, label: 'w-32', summary: 'w-16' },
  { parent: true, label: 'w-24', summary: 'w-20' },
  { parent: false, label: 'w-36', summary: 'w-28' },
  { parent: false, label: 'w-28', summary: 'w-20' },
]
</script>

<template>
  <div role="status" aria-busy="true" :aria-label="__('Loading menu')" class="menu-tree-skeleton">
    <div class="mb-2 flex h-9 items-center justify-between pe-1.5 lg:h-7 lg:pe-2.5">
      <Skeleton class="h-4 w-24 rounded-4" />
      <Skeleton class="h-3.5 w-16 rounded-4" />
    </div>
    <div
      v-for="(row, index) in ROWS"
      :key="index"
      class="skeleton-row -ms-1.5 flex h-11 items-center gap-1.5 lg:h-9 [@media(pointer:coarse)]:h-11"
      :data-parent="row.parent || undefined"
      :class="[row.parent ? '' : 'ps-6', row.parent && index ? 'mt-1.5' : '']"
    >
      <span class="flex size-6 shrink-0 items-center justify-center">
        <Skeleton v-if="row.parent" class="size-3.5 rounded-4" />
      </span>
      <div class="skeleton-entry">
        <Skeleton class="h-4 rounded-4" :class="row.label" />
        <Skeleton class="h-3 rounded-4" :class="row.summary" />
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Waits a beat, so a menu that loads at once does not flash its placeholder. */
.menu-tree-skeleton {
  animation: menu-tree-skeleton-in 140ms ease-out 120ms backwards;
}

.skeleton-entry {
  display: grid;
  gap: 0.375rem;
}

/* Two lines of text and their padding, as in the tree. */
@container (max-width: 469.98px) {
  .skeleton-row {
    height: 2.8175rem;
  }
}

/* The tree's own switch to two columns, asked of the same pane. */
@container (min-width: 470px) {
  .skeleton-entry {
    grid-template-columns: 12.5rem auto;
    align-items: center;
    column-gap: 0.75rem;
  }

  [data-parent] .skeleton-entry {
    grid-template-columns: 14rem auto;
  }
}

@keyframes menu-tree-skeleton-in {
  from {
    opacity: 0;
  }
}
</style>

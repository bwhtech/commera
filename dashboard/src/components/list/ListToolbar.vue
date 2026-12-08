<script setup>
/**
 * One toolbar for every list: tabs first, then search and the list's actions pushed to the end.
 * When the row is too narrow, search and actions wrap together to a right-aligned second row.
 */
</script>

<template>
  <div class="flex flex-wrap items-center gap-2">
    <slot name="tabs" />
    <div class="ms-auto flex min-w-0 max-w-full flex-1 flex-wrap items-center justify-end gap-2 sm:flex-none">
      <div class="min-w-0 flex-1 sm:w-56 sm:flex-none">
        <slot name="search" />
      </div>
      <slot />
    </div>
  </div>
</template>

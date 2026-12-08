<script setup>
/**
 * One toolbar for every list: tabs first, then search and the list's actions pushed to the end.
 * Below lg, search and actions take their own full row, the search growing into the room.
 * From lg they sit at the end of the tabs' row, or wrap together to a right-aligned second row.
 */
</script>

<template>
  <div class="flex flex-wrap items-center gap-2">
    <slot name="tabs" />
    <div class="ms-auto flex max-w-full flex-wrap items-center justify-end gap-2 max-lg:w-full">
      <div class="min-w-0 flex-1 lg:w-56 lg:flex-none">
        <slot name="search" />
      </div>
      <slot />
    </div>
  </div>
</template>

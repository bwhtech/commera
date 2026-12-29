<script setup>
defineProps({
  to: { type: Object, default: null },
  href: { type: String, default: null },
})
</script>

<template>
  <RouterLink v-if="to" :to="to" class="after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-outline-gray-5">
    <slot />
  </RouterLink>
  <a v-else-if="href" :href="href" target="_blank" class="after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-outline-gray-5">
    <slot />
  </a>
  <span v-else><slot /></span>
</template>

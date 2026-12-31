<script setup>
// One line of the plan card: a service, a notice, or the connection.
defineProps({
  icon: { type: String, required: true },
  iconClass: { type: String, default: 'text-ink-gray-6' },
  title: { type: String, required: true },
  description: { type: String, default: '' },
})
</script>

<template>
  <li class="flex gap-3 py-4">
    <span :class="[icon, iconClass, 'mt-0.5 size-4 shrink-0']" aria-hidden="true" />
    <div class="min-w-0 flex-1">
      <!-- On a narrow phone a long count moves under the title, so its words stay whole. A button stays beside it. -->
      <div class="flex flex-wrap items-baseline has-[button]:flex-nowrap has-[button]:items-center justify-between gap-x-4 gap-y-1">
        <p class="min-w-0 grow basis-28 break-words text-base font-medium text-ink-gray-8">{{ title }}</p>
        <!-- A button here is taller than the line, and takes no more room than a number does. -->
        <div class="-my-2 shrink-0"><slot name="end" /></div>
      </div>
      <p v-if="description" class="mt-1 text-pretty text-base leading-5 text-ink-gray-6 [overflow-wrap:anywhere]">{{ description }}</p>
      <slot />
    </div>
  </li>
</template>

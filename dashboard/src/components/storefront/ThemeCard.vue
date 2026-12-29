<script setup>
import Thumb from '../Thumb.vue'
import ThemeLink from './ThemeLink.vue'

defineProps({
  name: { type: String, required: true },
  image: { type: String, default: null },
  description: { type: String, default: '' },
  to: { type: Object, default: null },
  href: { type: String, default: null },
  muted: { type: Boolean, default: false },
  highlighted: { type: Boolean, default: false },
})
</script>

<template>
  <article class="group relative">
    <Thumb
      :image="image"
      pulse
      size="aspect-video w-full"
      class="border border-outline-gray-2 object-top ring-offset-2 ring-offset-surface-base transition-[border-color,box-shadow] duration-300 ease-out-strong motion-reduce:transition-none"
      :class="{ 'opacity-50': muted, 'ring-2 ring-outline-gray-5': highlighted, 'can-hover:group-hover:border-outline-gray-4': to || href }"
    />
    <div class="mt-2 flex min-h-8 items-center gap-3">
      <div class="flex min-w-0 flex-1 items-center gap-2">
        <h3 class="line-clamp-2 min-w-0 pb-0.5 text-base-medium leading-snug [overflow-wrap:anywhere]" :title="name" :class="muted ? 'text-ink-gray-5' : 'text-ink-gray-9'">
          <ThemeLink :to="to" :href="href" class="after:rounded-4 focus-visible:after:ring-offset-2">{{ name }}</ThemeLink>
        </h3>
        <slot name="badge" />
      </div>
      <div class="relative z-10 flex shrink-0 items-center gap-3">
        <slot name="actions" />
      </div>
    </div>
    <p v-if="description" class="mt-0.5 line-clamp-2 text-p-sm text-balance text-ink-gray-5">{{ description }}</p>
  </article>
</template>

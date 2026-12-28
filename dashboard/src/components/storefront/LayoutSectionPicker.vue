<script setup>
import { computed, onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { acceptsSection, pageLabel } from '../../data/themeLayout'
import { __ } from '../../data/translation'

const props = defineProps({
  schemas: { type: Array, required: true },
  group: { type: String, required: true },
})

const emit = defineEmits(['pick', 'back'])

const header = ref(null)
onMounted(() => header.value.querySelector('button').focus())

// Headings over one section each group nothing, so a short list goes without them.
const HEADINGS_FROM = 8

const categories = computed(() => {
  const grouped = new Map()
  for (const schema of props.schemas) {
    if (!acceptsSection(schema, props.group)) continue
    const category = schema.category || __('Other')
    if (!grouped.has(category)) grouped.set(category, [])
    grouped.get(category).push(schema)
  }
  const accepted = [...grouped.values()].flat()
  if (accepted.length < HEADINGS_FROM) return [{ label: null, schemas: accepted }]
  return [...grouped.entries()].map(([label, schemas]) => ({ label, schemas }))
})
</script>

<template>
  <div class="flex flex-col gap-3" data-section-picker>
    <div ref="header" class="touch-bar sticky -top-2 z-10 -mx-2 -mt-2 flex items-center gap-1 bg-surface-base px-2 pt-2 pb-1">
      <Button variant="ghost" icon="lucide-arrow-left rtl:-scale-x-100" :aria-label="__('Back to sections')" @click="emit('back')" />
      <h2 class="min-w-0 truncate text-base font-medium text-ink-gray-9">{{ __('Add section to {0}', [pageLabel(group)]) }}</h2>
    </div>

    <div v-for="category in categories" :key="category.label">
      <p v-if="category.label" class="px-8 [@media(pointer:coarse)]:px-11 text-sm text-ink-gray-5">{{ category.label }}</p>
      <div class="mt-1 flex flex-col">
        <button
          v-for="schema in category.schemas"
          :key="schema.type"
          type="button"
          class="truncate rounded-5 px-8 py-2 text-start [@media(pointer:coarse)]:px-11 [@media(pointer:coarse)]:py-3 text-base text-ink-gray-8 hover:bg-surface-gray-2 active:bg-surface-gray-3"
          :data-section-type="schema.type"
          @click="emit('pick', schema.type)"
        >
          {{ schema.name ?? schema.type }}
        </button>
      </div>
    </div>
  </div>
</template>

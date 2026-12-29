<script setup>
import { computed, ref } from 'vue'

const FIRST_SHOWN = 6

const props = defineProps({ items: { type: Array, required: true } })
defineEmits(['remove'])

const showsAll = ref(false)
const shown = computed(() => (showsAll.value ? props.items : props.items.slice(0, FIRST_SHOWN)))
const hiddenCount = computed(() => props.items.length - shown.value.length)
</script>

<template>
  <ul v-if="items.length" class="flex flex-wrap gap-1.5">
    <li
      v-for="item in shown"
      :key="item.value"
      class="flex h-7 min-w-0 max-w-full items-center rounded-4 bg-surface-gray-2 ps-2 text-sm text-ink-gray-8"
    >
      <span class="truncate" dir="auto" :title="item.label">{{ item.label }}</span>
      <button
        type="button"
        class="touch-target grid size-7 shrink-0 place-items-center rounded-4 text-ink-gray-5 can-hover:hover:text-ink-gray-8"
        :aria-label="__('Remove {0}', [item.label])"
        @click="$emit('remove', item.value)"
      >
        <span class="lucide-x size-3.5" aria-hidden="true" />
      </button>
    </li>
    <li v-if="hiddenCount">
      <button type="button" class="h-7 rounded-4 px-2 text-sm text-ink-gray-6 can-hover:hover:text-ink-gray-8" @click="showsAll = true">
        {{ __('Show {0} more', [hiddenCount]) }}
      </button>
    </li>
  </ul>
</template>

<script setup>
import { onMounted, useTemplateRef } from 'vue'
import { Icon } from 'frappe-ui'

const props = defineProps({
  icon: { type: [String, Function, Object], required: true },
  title: { type: String, required: true },
  summary: { type: Array, required: true },
  version: { type: String, default: null },
  // Back from its screen: focus returns to the row that opened it.
  takesFocus: { type: Boolean, default: false },
})

const button = useTemplateRef('button')
onMounted(() => props.takesFocus && button.value.focus())
</script>

<template>
  <li>
    <button
      ref="button"
      type="button"
      class="flex w-full scroll-my-12 items-center gap-3 rounded-4 px-2 py-3 text-start can-hover:hover:bg-surface-gray-1 active:bg-surface-gray-2 focus-visible:focus-ring"
    >
      <span class="grid size-8 shrink-0 place-items-center rounded-4 bg-surface-gray-2 text-ink-gray-6">
        <Icon :name="icon" class="size-4" />
      </span>
      <!-- Badges drop below the text when they would squeeze the name. -->
      <span class="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1.5">
        <span class="min-w-0 grow basis-28 min-[360px]:basis-36">
          <span class="flex items-baseline gap-2">
            <span class="min-w-0 break-words text-base text-ink-gray-8">{{ title }}</span>
            <span v-if="version" class="shrink-0 text-sm text-ink-gray-6">{{ version }}</span>
          </span>
          <!-- A dot sits in each part's start padding, and the clip hides the one that starts a line. -->
          <span class="mt-1 block overflow-hidden text-sm text-ink-gray-6">
            <span class="-ms-3 flex flex-wrap">
              <span v-for="part in summary" :key="part" class="relative ps-3 before:absolute before:start-1 before:content-['·']">{{ part }}</span>
            </span>
          </span>
        </span>
        <span v-if="$slots.default" class="flex flex-wrap gap-1"><slot /></span>
      </span>
      <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
    </button>
  </li>
</template>

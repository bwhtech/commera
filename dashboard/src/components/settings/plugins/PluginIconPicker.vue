<script setup>
import { nextTick } from 'vue'
import { Popover } from 'frappe-ui'
import icons from '../../../../../commera/sdk/plugin_icons.json'
import { __ } from '../../../data/translation'
import { iconName, lucideIcon } from '../../../ia/plugins'

const model = defineModel({ type: String, default: '' })

// Opens on the current icon, scrolled into view, instead of the first one.
async function focusCurrent({ el }) {
  await nextTick()
  const current = el.querySelector('[aria-pressed="true"]') ?? el.querySelector('button')
  current.focus()
}

function pick(icon, close) {
  model.value = icon
  close()
}
</script>

<template>
  <Popover align="start" :offset="4" :auto-focus="false">
    <template #trigger="{ open }">
      <button
        type="button"
        class="touch-target inline-flex h-8 shrink-0 items-center gap-2 rounded-4 border border-outline-gray-2 px-2.5 text-ink-gray-7 hover:bg-surface-gray-1 focus-visible:focus-ring"
        :class="{ 'bg-surface-gray-2': open }"
        :aria-label="__('Change icon, now {0}', [iconName(model)])"
      >
        <span :class="[lucideIcon(model), 'size-4']" aria-hidden="true" />
        <span class="lucide-chevron-down size-3.5 text-ink-gray-5" aria-hidden="true" />
      </button>
    </template>

    <template #default="{ close }">
      <div
        class="grid max-h-[min(29rem,60dvh)] grid-cols-6 gap-1 overflow-y-auto overscroll-contain p-2 sm:max-h-80 sm:grid-cols-8"
        role="group"
        :aria-label="__('Icons')"
        @vue:mounted="focusCurrent"
      >
        <button
          v-for="icon in icons"
          :key="icon"
          type="button"
          class="grid size-10 place-items-center rounded-4 sm:size-8 text-ink-gray-7 can-hover:hover:bg-surface-gray-2 focus-visible:focus-ring"
          :class="{ 'bg-surface-gray-3 text-ink-gray-9': icon === model }"
          :aria-label="iconName(icon)"
          :aria-pressed="icon === model"
          :title="iconName(icon)"
          @click="pick(icon, close)"
        >
          <span :class="[lucideIcon(icon), 'size-4']" aria-hidden="true" />
        </button>
      </div>
    </template>
  </Popover>
</template>

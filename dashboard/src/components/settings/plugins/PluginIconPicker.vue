<script setup>
import { Popover } from 'frappe-ui'
import icons from '../../../../../commera/sdk/plugin_icons.json'
import { __ } from '../../../data/translation'
import { lucideIcon } from '../../../ia/plugins'

const model = defineModel({ type: String, default: '' })

function pick(icon, close) {
  model.value = icon
  close()
}

function iconName(icon) {
  return icon.replaceAll('-', ' ')
}
</script>

<template>
  <Popover align="end" :offset="4">
    <template #trigger="{ open }">
      <button
        type="button"
        class="inline-flex h-8 shrink-0 items-center gap-2 rounded-4 border border-outline-gray-2 px-2.5 text-ink-gray-7 hover:bg-surface-gray-1 focus-visible:focus-ring"
        :class="{ 'bg-surface-gray-2': open }"
        :aria-label="__('Change icon, now {0}', [iconName(model)])"
      >
        <span :class="[lucideIcon(model), 'size-4']" aria-hidden="true" />
        <span class="lucide-chevron-down size-3.5 text-ink-gray-5" aria-hidden="true" />
      </button>
    </template>

    <template #default="{ close }">
      <div class="grid max-h-72 grid-cols-8 gap-1 overflow-y-auto p-2" role="group" :aria-label="__('Icons')">
        <button
          v-for="icon in icons"
          :key="icon"
          type="button"
          class="grid size-8 place-items-center rounded-4 text-ink-gray-7 hover:bg-surface-gray-2 focus-visible:focus-ring"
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

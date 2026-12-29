<script setup>
import { computed } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import ResponsiveButton from '../ResponsiveButton.vue'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'

// What both labels need, then what "Add section" needs beside an icon.
const BOTH_LABELS_ROOM = 263
const ADD_LABEL_ROOM = 156

const props = defineProps({
  loading: { type: Boolean, default: false },
  // What the list knows of a menu before its entries arrive.
  listed: { type: Object, default: null },
  // Width left beside the menu's name. Settings gives up its label first.
  room: { type: Number, default: Infinity },
})

const { menu, menuType, ready, selectedName, settingsOpen, guardDirty, openAddDialog } = useNavMenu()

// A finger gets a gap 8px wider between the two.
const isCoarse = useMediaQuery('(pointer: coarse)')
const labelRoom = computed(() => props.room - (isCoarse.value ? 8 : 0))

const isReady = computed(() => ready.value && !props.loading)
const hasEntries = computed(() => (isReady.value ? menu.value.length > 0 : props.listed?.entries !== 0))
const type = computed(() => (props.loading ? props.listed?.menu_type : menuType.value))
const addLabel = computed(() => (type.value === 'Footer' ? __('Add column') : __('Add section')))

async function toggleSettings() {
  if (!isReady.value) return
  if (settingsOpen.value) {
    settingsOpen.value = false
    return
  }
  if (!(await guardDirty())) return
  selectedName.value = null
  settingsOpen.value = true
}
</script>

<template>
  <!-- Touch areas reach 8px past each button, so a finger needs the wider gap. -->
  <div class="flex shrink-0 items-center gap-2 [@media(pointer:coarse)]:gap-4">
    <ResponsiveButton
      icon="lucide-settings-2"
      class="touch-target"
      data-menu-settings
      :label="__('Menu settings')"
      :compact="labelRoom < BOTH_LABELS_ROOM"
      :disabled="!isReady"
      :aria-pressed="settingsOpen"
      :class="settingsOpen ? '!bg-surface-gray-3 ring-1 ring-outline-gray-3' : ''"
      @click="toggleSettings"
    />
    <ResponsiveButton
      v-if="hasEntries"
      icon="lucide-plus"
      variant="solid"
      theme="gray"
      class="touch-target"
      :label="addLabel"
      :compact="labelRoom < ADD_LABEL_ROOM"
      :disabled="!isReady"
      @click="openAddDialog('')"
    />
  </div>
</template>

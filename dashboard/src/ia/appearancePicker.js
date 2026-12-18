import { ref } from 'vue'

// Both shells' account menus and the command palette open the one dialog App.vue mounts.
export const appearancePickerOpen = ref(false)

export function openAppearancePicker() {
  appearancePickerOpen.value = true
}

<script setup>
import { computed, ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import MenuSettings from '../../components/storefront/MenuSettings.vue'
import NavigationEditor from '../../components/storefront/NavigationEditor.vue'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'

const props = defineProps({
  menu: { type: String, required: true },
})

const { menuName, menuTitle, selectedName, settingsOpen } = useNavMenu()

// The store keeps the last menu opened, so its title only counts once it is this menu's.
const title = computed(() => (menuName.value === props.menu && menuTitle.value) || __('Menu'))

const settingsMounted = ref(false)

watch(settingsOpen, (open) => {
  if (!open) settingsMounted.value = false
})

async function toggleSettings() {
  selectedName.value = null
  if (settingsOpen.value) {
    settingsOpen.value = false
    return
  }
  settingsMounted.value = true
  await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  settingsOpen.value = true
}
</script>

<template>
  <AppPageHeader
    :title="title"
    back-to="/storefront/menus"
    :breadcrumbs="[{ label: __('Menus'), route: '/storefront/menus' }, { label: title }]"
  >
    <template #actions>
      <Button
        icon-left="lucide-settings-2"
        :label="__('Menu settings')"
        :aria-pressed="settingsOpen"
        :class="{ '!bg-surface-gray-4': settingsOpen }"
        @click="toggleSettings"
      />
    </template>
  </AppPageHeader>

  <div class="flex min-h-0 flex-1 overflow-hidden">
    <div class="flex min-w-0 flex-1 flex-col" :class="{ 'max-sm:hidden': settingsOpen }">
      <NavigationEditor :key="menu" :menu-id="menu" />
    </div>

    <aside
      v-if="settingsMounted"
      class="relative shrink-0 overflow-hidden border-s border-outline-gray-1 transition-[width] duration-200 motion-reduce:transition-none"
      :class="settingsOpen ? 'w-full sm:w-96' : 'w-0'"
    >
      <MenuSettings class="absolute inset-y-0 end-0 w-full sm:w-96" />
    </aside>
  </div>
</template>

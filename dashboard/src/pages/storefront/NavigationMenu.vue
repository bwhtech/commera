<script setup>
import { computed, onMounted } from 'vue'
import { usePageQuery } from '../../utils/pageWidth'
import { Badge, Breadcrumbs, Button, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import ResponsiveButton from '../../components/ResponsiveButton.vue'
import NavigationEditor from '../../components/storefront/NavigationEditor.vue'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'

const props = defineProps({
  menu: { type: String, required: true },
})

const {
  menu: menuNodes,
  menuName,
  menuTitle,
  menuType,
  menuLive,
  loaded,
  ready,
  panelOpen,
  loadError,
  selected,
  selectedName,
  settingsOpen,
  settingsSaveState,
  pathTo,
  guardDirty,
  openAddDialog,
  resetPanels,
} = useNavMenu()

const isDesktop = usePageQuery('(min-width: 1024px)')
const isCurrentMenu = computed(() => menuName.value === props.menu)
const showTitleSkeleton = computed(() => !isCurrentMenu.value || !loaded.value)
const title = computed(() => (isCurrentMenu.value && menuTitle.value) || __('Menus'))
const isFooter = computed(() => menuType.value === 'Footer')
const showHeaderAdd = computed(() => ready.value && menuNodes.value.length > 0)
const drilledIn = computed(() => !isDesktop.value && panelOpen.value)

const mobileParentPath = computed(() => {
  if (!selected.value) return ''
  return pathTo(selected.value.name)
    .slice(0, -1)
    .map((node) => node.label)
    .join(' / ')
})

onMounted(() => resetPanels())

async function closeMobilePanel() {
  if (!(await guardDirty())) return
  selectedName.value = null
  settingsOpen.value = false
}

async function toggleSettings() {
  if (!ready.value) return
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
  <AppPageHeader :title="title" :back-to="drilledIn ? null : '/storefront/menus'">
    <template #title>
      <div v-if="drilledIn" class="flex min-h-10 min-w-0 items-center gap-1.5">
        <Button
          variant="ghost"
          icon="lucide-chevron-left"
          class="-ms-2 shrink-0 rtl:rotate-180"
          :aria-label="__('Back')"
          @click="closeMobilePanel"
        />
        <div class="min-w-0 flex-1">
          <p v-if="selected && mobileParentPath" class="truncate text-xs leading-tight text-ink-gray-6">
            <bdi>{{ mobileParentPath }}</bdi>
          </p>
          <div class="flex items-center gap-2">
            <h1 class="truncate text-lg-semibold leading-tight text-ink-gray-9">
              <bdi>{{ settingsOpen ? __('Menu settings') : selected?.label }}</bdi>
            </h1>
            <span v-if="settingsOpen && settingsSaveState === 'saving'" class="shrink-0 text-xs text-ink-gray-6">
              {{ __('Saving…') }}
            </span>
            <span v-else-if="settingsOpen && settingsSaveState === 'saved'" class="shrink-0 text-xs text-ink-gray-6">
              {{ __('Saved') }}
            </span>
          </div>
        </div>
      </div>

      <div v-else class="flex min-h-10 min-w-0 items-center gap-2">
        <template v-if="showTitleSkeleton">
          <div class="hidden items-center gap-1.5 sm:flex">
            <RouterLink to="/storefront/menus" class="text-lg text-ink-gray-6 hover:text-ink-gray-8">
              {{ __('Menus') }}
            </RouterLink>
            <span class="text-sm text-ink-gray-4" aria-hidden="true">/</span>
            <Skeleton class="h-5 w-28 rounded-4" />
          </div>
          <Skeleton class="h-5 w-28 rounded-4 sm:hidden" />
        </template>

        <template v-else-if="loadError">
          <Breadcrumbs class="min-w-0" :items="[{ label: __('Menus'), route: '/storefront/menus' }]" />
        </template>

        <template v-else>
          <Breadcrumbs
            class="hidden min-w-0 sm:flex"
            :items="[{ label: __('Menus'), route: '/storefront/menus' }, { label: title }]"
          />
          <h1 class="min-w-0 truncate text-lg-semibold text-ink-gray-8 sm:hidden" :title="title">
            <bdi>{{ title }}</bdi>
          </h1>
          <Badge
            v-if="ready && menuLive"
            class="shrink-0"
            variant="subtle"
            theme="green"
            :label="__('Live')"
          />
        </template>
      </div>
    </template>

    <template #actions>
      <template v-if="!drilledIn && !loadError">
        <ResponsiveButton
          icon="lucide-settings-2"
          :label="__('Menu settings')"
          :disabled="!ready"
          :aria-pressed="settingsOpen"
          :class="settingsOpen ? '!bg-surface-gray-3 ring-1 ring-outline-gray-3' : ''"
          @click="toggleSettings"
        />
        <Skeleton v-if="showTitleSkeleton" class="hidden h-7 w-[118px] rounded-4 sm:block" />
        <ResponsiveButton
          v-else-if="showHeaderAdd"
          icon="lucide-plus"
          variant="solid"
          theme="gray"
          :label="isFooter ? __('Add column') : __('Add section')"
          @click="openAddDialog('')"
        />
      </template>
    </template>
  </AppPageHeader>

  <div class="flex min-h-full flex-1 flex-col sm:min-h-0 sm:overflow-hidden">
    <NavigationEditor :key="props.menu" :menu-id="props.menu" />
  </div>
</template>

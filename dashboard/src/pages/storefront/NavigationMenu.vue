<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useElementSize } from '@vueuse/core'
import { Badge, Breadcrumbs, Button, PageHeaderBackButton, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import MenuHeaderActions from '../../components/storefront/MenuHeaderActions.vue'
import MenuPaneHeader from '../../components/storefront/MenuPaneHeader.vue'
import NavigationEditor from '../../components/storefront/NavigationEditor.vue'
import { useMenuList } from '../../data/menuList'
import { useNavMenu } from '../../data/navMenu'
import { usePageQuery } from '../../utils/pageWidth'
import { useIsMobile } from '../../utils/useIsMobile'
import { __ } from '../../data/translation'

const props = defineProps({
  menu: { type: String, required: true },
})

const {
  menuName,
  menuTitle,
  menuLive,
  loaded,
  ready,
  panelOpen,
  loadError,
  selected,
  selectedLabel,
  selectedName,
  settingsOpen,
  settingsSaveState,
  pathTo,
  guardDirty,
  resetPanels,
} = useNavMenu()

const LIST_ROUTE = '/storefront/menus'
// What a header holds besides the menu's name and its buttons. A page header has its crumb too.
const PANE_CHROME = 16
const PAGE_CHROME = 116
const BADGE_ROOM = 43

const isMobile = useIsMobile()
const isDesktop = usePageQuery('(min-width: 1024px)')
const paneHeader = ref(null)
const page = ref(null)
const { width: paneHeaderWidth } = useElementSize(paneHeader)
const { width: pageWidth } = useElementSize(page)
// The name keeps its full width for as long as the buttons have a label to give up.
const titleRow = ref(null)
const nameWidth = ref(0)
const actionsRoom = computed(() => {
  const room = isDesktop.value ? paneHeaderWidth.value - PANE_CHROME : pageWidth.value - PAGE_CHROME
  if (!paneHeaderWidth.value && !pageWidth.value) return Infinity
  return room - nameWidth.value - (showLive.value ? BADGE_ROOM : 0)
})

const isCurrentMenu = computed(() => menuName.value === props.menu)
const isLoading = computed(() => !isCurrentMenu.value || !loaded.value)
// The list already knows the menu's name, so switching menus names the next one at once.
const { menus } = useMenuList()
const listed = computed(() => menus.value.find((menu) => menu.name === props.menu))
const title = computed(() => (isCurrentMenu.value && menuTitle.value) || listed.value?.title || '')
const isLive = computed(() => (ready.value && isCurrentMenu.value ? menuLive.value : Boolean(listed.value?.in_use)))
const showLive = computed(() => Boolean(title.value) && isLive.value && !loadError.value)
const drilledIn = computed(() => !isDesktop.value && panelOpen.value)
const parents = computed(() => (selected.value ? pathTo(selected.value.name).slice(0, -1) : []))
const drilledTitle = computed(() => (settingsOpen.value ? __('Menu settings') : selectedLabel.value))
const breadcrumbs = computed(() => {
  const crumbs = [{ label: __('Menus'), route: LIST_ROUTE }]
  if (title.value) crumbs.push({ label: title.value, onClick: () => drilledIn.value && closeMobilePanel() })
  if (!drilledIn.value) return crumbs
  for (const node of parents.value) crumbs.push({ label: node.label, onClick: () => openParent(node) })
  crumbs.push({ label: drilledTitle.value })
  return crumbs
})

watch(
  [title, drilledIn, isDesktop, paneHeaderWidth, pageWidth],
  () => {
    nameWidth.value = titleRow.value?.querySelector('[data-menu-name], [aria-current="page"] > span')?.scrollWidth ?? 0
  },
  { flush: 'post' },
)

// Breadcrumbs measures its room only when it mounts, so a new path or a new width mounts it again.
const breadcrumbsKey = computed(() =>
  [...breadcrumbs.value.map((crumb) => crumb.label), drilledIn.value ? Math.round(pageWidth.value) : ''].join('/'),
)

const saveState = computed(() => {
  if (!settingsOpen.value) return ''
  return { saving: __('Saving…'), saved: __('Saved') }[settingsSaveState.value] ?? ''
})

const mobileParentPath = computed(() => parents.value.map((node) => node.label).join(' / '))

onMounted(() => resetPanels())

async function openParent(node) {
  if (!(await guardDirty())) return
  selectedName.value = node.name
  await nextTick()
  document.querySelector('[data-panel-heading]')?.focus({ preventScroll: true })
}

async function closeMobilePanel() {
  if (!(await guardDirty())) return
  selectedName.value = null
  settingsOpen.value = false
}
</script>

<template>
  <AppPageHeader v-if="!isDesktop" :title="title || __('Menus')">
    <template #title>
      <div v-if="drilledIn && isMobile" class="flex min-h-10 min-w-0 items-center gap-1">
        <Button
          variant="ghost"
          size="md"
          icon="lucide-chevron-left"
          class="touch-target -ms-2 shrink-0 rtl:rotate-180"
          :label="__('Back')"
          @click="closeMobilePanel"
        />
        <div class="min-w-0 flex-1">
          <p v-if="selected && mobileParentPath" class="truncate text-xs leading-tight text-ink-gray-6">
            <bdi>{{ mobileParentPath }}</bdi>
          </p>
          <div class="flex items-center gap-2">
            <h1 data-panel-heading tabindex="-1" class="line-clamp-2 break-words outline-none text-lg-semibold leading-tight text-ink-gray-8">
              <bdi>{{ drilledTitle }}</bdi>
            </h1>
            <span v-if="saveState" class="shrink-0 text-xs text-ink-gray-6">{{ saveState }}</span>
          </div>
        </div>
      </div>

      <div v-else ref="titleRow" class="flex min-h-10 min-w-0 flex-1 items-center gap-2 max-sm:gap-1">
        <PageHeaderBackButton v-if="isMobile" class="touch-target -ms-2 shrink-0" :fallback-route="LIST_ROUTE" />
        <template v-if="!isMobile">
          <Breadcrumbs
            :key="breadcrumbsKey"
            class="menu-crumbs min-w-0 [@media(pointer:coarse)]:[&_a]:py-3.5 [@media(pointer:coarse)]:[&_button]:py-3.5"
            :items="breadcrumbs"
          />
          <!-- After the path, so Tab goes from the open entry's title into its form. -->
          <h1 class="sr-only" tabindex="-1" :data-panel-heading="drilledIn || undefined">{{ drilledIn ? drilledTitle : title || __('Menus') }}</h1>
        </template>
        <h1 v-else-if="title" class="min-w-0 truncate text-lg-semibold text-ink-gray-8" :title="title">
          <bdi>{{ title }}</bdi>
        </h1>
        <Skeleton v-if="!title && isLoading" class="h-5 w-28 rounded-4" />
        <h1 v-else-if="!title && isMobile" class="text-lg-semibold text-ink-gray-8">{{ __('Menus') }}</h1>
        <Badge v-if="showLive && !drilledIn" class="shrink-0" variant="subtle" theme="green" :label="__('Live')" />
        <span v-if="drilledIn && saveState" class="shrink-0 text-xs text-ink-gray-6">{{ saveState }}</span>
      </div>
    </template>

    <template v-if="!drilledIn && !loadError" #actions>
      <MenuHeaderActions :loading="isLoading" :listed="listed" :room="actionsRoom" />
    </template>
  </AppPageHeader>

  <div ref="page" class="flex min-h-full flex-1 flex-col sm:min-h-0 sm:overflow-hidden">
    <NavigationEditor :key="props.menu" :menu-id="props.menu">
      <template v-if="isDesktop" #header>
        <MenuPaneHeader ref="paneHeader">
          <div ref="titleRow" class="flex min-w-0 flex-1 items-center gap-2">
            <h1 v-if="title" data-menu-name class="min-w-0 truncate text-lg-semibold text-ink-gray-8" :title="title">
              <bdi>{{ title }}</bdi>
            </h1>
            <Skeleton v-else-if="isLoading" class="h-5 w-28 rounded-4" />
            <Badge v-if="showLive" class="shrink-0" variant="subtle" theme="green" :label="__('Live')" />
          </div>
          <MenuHeaderActions v-if="!loadError" :loading="isLoading" :listed="listed" :room="actionsRoom" />
        </MenuPaneHeader>
      </template>
    </NavigationEditor>
  </div>
</template>

<style scoped>
/* The open entry's name stays whole. When the path has no room left, Breadcrumbs folds its start into a menu. */
.menu-crumbs :deep(> div:first-child:last-child > button:nth-of-type(n + 2)[aria-current]),
.menu-crumbs :deep(> div:first-child:last-child > button:not([aria-current])),
.menu-crumbs :deep(> div:last-child > a) {
  flex-shrink: 0;
}

.menu-crumbs :deep(> div:last-child > button:not([aria-current])) {
  max-width: 26vw;
}

.menu-crumbs :deep(> div:last-child:not(:first-child) > button:not([aria-current])) {
  flex-shrink: 10000;
  min-width: 2.25rem;
  max-width: none;
}

.menu-crumbs :deep(> div:last-child > button:not([aria-current]) > span) {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (pointer: coarse) {
  .menu-crumbs :deep(> button) {
    position: relative;
  }

  .menu-crumbs :deep(> button)::after {
    content: '';
    position: absolute;
    inset: -0.5rem;
  }
}
</style>

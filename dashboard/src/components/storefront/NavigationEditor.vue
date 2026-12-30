<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { onKeyStroke, useElementSize, useMediaQuery, useWindowSize } from '@vueuse/core'
import { usePageQuery } from '../../utils/pageWidth'
import { Button, Dropdown, Tooltip, Tree, dialog, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import AddMenuEntryDialog from './AddMenuEntryDialog.vue'
import MenuSettings from './MenuSettings.vue'
import MenuTreeSkeleton from './MenuTreeSkeleton.vue'
import NavInspector from './NavInspector.vue'
import { errorMessage } from '../../data/errors'
import { useMenuList } from '../../data/menuList'
import { useNavMenu } from '../../data/navMenu'
import { useIsMobile } from '../../utils/useIsMobile'
import { __ } from '../../data/translation'

const props = defineProps({
  menuId: { type: String, required: true },
})

const {
  menu,
  menuName,
  menuType,
  menuLive,
  expandedKeys,
  loaded,
  ready,
  panelOpen,
  loadError,
  selected,
  selectedName,
  settingsOpen,
  addingUnder,
  addingOpen,
  savedTreeScrollTop,
  findNode,
  loading,
  load,
  call,
  mutate,
  depthOf,
  canNest,
  canAddChild,
  validParentsFor,
  guardDirty,
  openAddDialog,
} = useNavMenu()

const { menus } = useMenuList()
const isMobile = useIsMobile()
const isDesktop = usePageQuery('(min-width: 1024px)')
const prefersReducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)')
const isCoarse = useMediaQuery('(pointer: coarse)')
const { width: windowWidth } = useWindowSize()

const isFooter = computed(() => menuType.value === 'Footer')
const showSkeleton = computed(() => !loaded.value || (loading.value && !menu.value.length && !loadError.value))
const busyNode = ref(null)
const highlightedName = ref(null)
let highlightTimer = null

const totalEntries = computed(() => {
  let count = 0
  const walk = (nodes) => {
    for (const node of nodes) {
      count += 1
      walk(node.children ?? [])
    }
  }
  walk(menu.value)
  return count
})

const entryCountLabel = computed(() =>
  totalEntries.value === 1 ? __('1 entry') : __('{0} entries', [totalEntries.value]),
)

const parentKeys = computed(() => {
  const keys = []
  const walk = (nodes) => {
    for (const node of nodes) {
      if (!node.children?.length) continue
      keys.push(node.name)
      walk(node.children)
    }
  }
  walk(menu.value)
  return keys
})

// Each entry under a hidden one, with the nearest entry that hides it.
const hiddenBy = computed(() => {
  const hiders = new Map()
  const walk = (nodes, hider) => {
    for (const node of nodes) {
      if (hider) hiders.set(node.name, hider)
      walk(node.children ?? [], node.visible ? hider : node)
    }
  }
  walk(menu.value, null)
  return hiders
})

const allExpanded = computed(() => parentKeys.value.every((key) => expandedKeys.value.includes(key)))

function toggleExpandAll() {
  expandedKeys.value = allExpanded.value ? [] : [...parentKeys.value]
}

// The list beside the pane is the way out, so the button is for a dead end that stands alone.
const showBackToMenus = computed(
  () => !errorDetails.value.retryable && (!isDesktop.value || !menus.value.length),
)

const errorDetails = computed(() => {
  const err = loadError.value
  const status = err?.status ?? err?.httpStatus ?? err?.statusCode
  const type = String(err?.type ?? err?.exc_type ?? '')
  if (status === 404 || type === 'DoesNotExistError') {
    return {
      title: __('This menu could not be found'),
      description: __('It may have been deleted.'),
      retryable: false,
    }
  }
  if (status === 403 || type === 'PermissionError') {
    return {
      title: __('You do not have access to this menu'),
      description: __('Ask a store admin if you need permission to edit menus.'),
      retryable: false,
    }
  }
  return {
    title: __('Could not load this menu'),
    description: errorMessage(err, __('Check your connection and try again.')),
    retryable: true,
  }
})

onMounted(() => load(props.menuId))

onBeforeRouteLeave(() => guardDirty())
onBeforeRouteUpdate(() => guardDirty())

function isMenuNode(node) {
  return findNode(String(node.name)) !== null
}

function canDrop({ node, target, position }) {
  if (!isMenuNode(node)) return false
  const targetDepth = depthOf(String(target.name))
  const parentDepth = position === 'inside' ? targetDepth : targetDepth - 1
  return canNest(node, parentDepth)
}

async function onDragEnd(info) {
  if (!info) return
  const name = String(info.node.name)
  const toParent = info.to === null ? '' : String(info.to)
  busyNode.value = name
  try {
    const moved = await mutate('move_node', { name, to_parent: toParent, target_index: info.newIndex }, toParent)
    if (!moved) await load()
  } finally {
    busyNode.value = null
  }
}

const PANEL_WIDTH_KEY = 'commera-menu-panel-width'
const PANEL_DEFAULT_WIDTH = 384
const PANEL_MIN_WIDTH = 320
const PANEL_MAX_WIDTH = 640
const PANEL_STEP = 32
// The sidebar, the menu list, and a tree with room for its destination column keep this much.
const PANEL_RESERVED_WIDTH = 960

function readPanelWidth() {
  try {
    const saved = Number(window.localStorage.getItem(PANEL_WIDTH_KEY))
    return Number.isFinite(saved) && saved >= PANEL_MIN_WIDTH ? saved : PANEL_DEFAULT_WIDTH
  } catch {
    return PANEL_DEFAULT_WIDTH
  }
}

const rawPanelWidth = ref(readPanelWidth())
const maxAllowedWidth = computed(() =>
  Math.min(PANEL_MAX_WIDTH, Math.max(PANEL_MIN_WIDTH, windowWidth.value - PANEL_RESERVED_WIDTH)),
)
const canResize = computed(() => maxAllowedWidth.value > PANEL_MIN_WIDTH)
const panelWidth = computed(() =>
  Math.min(maxAllowedWidth.value, Math.max(PANEL_MIN_WIDTH, rawPanelWidth.value)),
)
let resizeStart = null

function setPanelWidth(width) {
  rawPanelWidth.value = Math.min(maxAllowedWidth.value, Math.max(PANEL_MIN_WIDTH, Math.round(width)))
  try {
    window.localStorage.setItem(PANEL_WIDTH_KEY, String(rawPanelWidth.value))
  } catch {}
}

function resizeDirection() {
  return document.documentElement.dir === 'rtl' ? -1 : 1
}

function startResize(event) {
  resizeStart = { x: event.clientX, width: panelWidth.value, direction: resizeDirection() }
  event.currentTarget.setPointerCapture(event.pointerId)
}

function resize(event) {
  if (!resizeStart) return
  setPanelWidth(resizeStart.width + (resizeStart.x - event.clientX) * resizeStart.direction)
}

function stopResize() {
  resizeStart = null
}

function stepResize(delta) {
  setPanelWidth(panelWidth.value + delta * resizeDirection())
}

const treeContainer = ref(null)
const { width: treeWidth } = useElementSize(treeContainer)
// The same width as the container query that leaves a warning only its icon.
const isIconOnly = computed(() => isDesktop.value && !isCoarse.value && treeWidth.value < 470)

// The entry whose details were last open, or null after the menu's settings.
let lastSelectedKey = null
watch([selectedName, settingsOpen], ([name, settings]) => {
  if (name) lastSelectedKey = name
  else if (settings) lastSelectedKey = null
})

function scrollHost() {
  return isDesktop.value
    ? treeContainer.value
    : document.querySelector('[data-slot="mobile-shell-scroll"]')
}

// A section's item holds its children's items, so the row is found from its own label up.
function focusRow(name) {
  treeContainer.value
    ?.querySelector(`[data-entry-name="${CSS.escape(name)}"]`)
    ?.closest('[role="treeitem"]')
    ?.focus({ preventScroll: true })
}

function restoreFocus() {
  if (lastSelectedKey) focusRow(lastSelectedKey)
  else document.querySelector('[data-menu-settings]')?.focus({ preventScroll: true })
}

// A panel turned around mid-way carries on from where it is, in either direction.
const resumeFrom = ref(null)
const leaveOpacity = ref('')
watch(panelOpen, (open) => {
  const entering = !open && document.querySelector('aside.commera-menu-panel-enter-active')
  leaveOpacity.value = entering ? getComputedStyle(entering).opacity : ''
  const leaving = open && document.querySelector('aside.commera-menu-panel-leave-active')
  if (!leaving) return (resumeFrom.value = null)
  const { transform, opacity } = getComputedStyle(leaving)
  resumeFrom.value = { x: new DOMMatrix(transform).m41, opacity }
})

function holdOpacity(panel) {
  panel.style.opacity = leaveOpacity.value
}

function placePanel(panel) {
  if (!resumeFrom.value) return
  panel.style.setProperty('--panel-from', `${resumeFrom.value.x}px`)
  panel.style.setProperty('--panel-from-opacity', resumeFrom.value.opacity)
}

watch(panelOpen, async (open, wasOpen) => {
  if (isDesktop.value) return
  if (open && !wasOpen) {
    savedTreeScrollTop.value = scrollHost()?.scrollTop ?? 0
    await nextTick()
    scrollHost()?.scrollTo({ top: 0 })
    document.querySelector('[data-panel-heading]')?.focus({ preventScroll: true })
  } else if (!open && wasOpen) {
    await nextTick()
    scrollHost()?.scrollTo({ top: savedTreeScrollTop.value })
    restoreFocus()
  }
})

async function closePanel() {
  if (!(await guardDirty())) return
  selectedName.value = null
  settingsOpen.value = false
  if (!isDesktop.value) return
  await nextTick()
  restoreFocus()
}

function hasOpenOverlay() {
  return Boolean(document.querySelector('[role="dialog"], [role="menu"], [role="listbox"]'))
}

onKeyStroke('Escape', () => {
  if (!panelOpen.value || hasOpenOverlay()) return
  closePanel()
})

const adding = ref(false)
const addTitle = computed(() => {
  if (addingUnder.value) {
    const parent = findNode(addingUnder.value)
    return parent ? __('Add entry inside {0}', [parent.label]) : __('Add entry')
  }
  return isFooter.value ? __('Add column') : __('Add section')
})

async function selectEntry(name) {
  if (selectedName.value === name && !settingsOpen.value) return
  if (!(await guardDirty())) return
  settingsOpen.value = false
  selectedName.value = name
}

function onTreeKeydownCapture(event) {
  const item = event.target?.closest?.('[role="treeitem"]')
  if (!item || event.target !== item) return
  const entry = item.querySelector('[data-entry-name]')
  if (!entry) return

  if (event.key === 'Enter') {
    event.preventDefault()
    event.stopPropagation()
    selectEntry(entry.dataset.entryName)
  } else if ((event.key === 'F10' && event.shiftKey) || event.key === 'ContextMenu') {
    event.preventDefault()
    event.stopPropagation()
    item.querySelector('[data-row-actions] button')?.click()
  }
}

async function saveEntry(entry) {
  const parent = addingUnder.value
  adding.value = true
  try {
    const result = await mutate('add_node', { menu: menuName.value, parent, ...entry }, parent)
    if (!result) return
    addingOpen.value = false
    toast.success(__('Menu entry added'))
    if (result.addedName) {
      highlightedName.value = result.addedName
      clearTimeout(highlightTimer)
      highlightTimer = setTimeout(() => {
        highlightedName.value = null
      }, 900)
      await nextTick()
      treeContainer.value
        ?.querySelector(`[data-entry-name="${CSS.escape(result.addedName)}"]`)
        ?.scrollIntoView({
          block: 'nearest',
          behavior: prefersReducedMotion.value ? 'auto' : 'smooth',
        })
    }
  } finally {
    adding.value = false
  }
}

function hasTarget(node) {
  if (node.link_type === 'Collection') return Boolean(node.collection)
  if (node.link_type === 'Product') return Boolean(node.product)
  if (node.link_type === 'Page') return Boolean(node.page)
  if (node.link_type === 'Brand') return Boolean(node.brand)
  if (node.link_type === 'URL') return Boolean(node.url)
  if (node.link_type === 'Item Group') return Boolean(node.item_groups?.length)
  return false
}

function isMissingTarget(node) {
  return Boolean(node.link_type) && !hasTarget(node)
}

function isNotPublished(node) {
  return ['Collection', 'Product', 'Page'].includes(node.link_type) && hasTarget(node) && !node.link_resolved
}

function targetSummary(node, collapsed = false) {
  let base = ''
  if (isMissingTarget(node)) base = ''
  else if (node.link_type === 'Item Group') {
    const total = node.item_groups?.length ?? 0
    if (total) base = total === 1 ? __('1 linked group') : __('{0} linked groups', [total])
  } else if (node.link_type === 'Collection') {
    base = node.link_label ? __('Collection · {0}', [node.link_label]) : __('Collection')
  } else if (node.link_type === 'Product') {
    base = node.link_label ? __('Product · {0}', [node.link_label]) : __('Product')
  } else if (node.link_type === 'Page') {
    base = node.link_label ? __('Page · {0}', [node.link_label]) : __('Page')
  } else if (node.link_type === 'Brand') {
    base = __('Brand · {0}', [node.brand])
  } else if (node.link_type === 'URL') {
    base = node.url
  }
  const nested =
    collapsed && node.children?.length
      ? node.children.length === 1
        ? __('1 nested')
        : __('{0} nested', [node.children.length])
      : ''
  if (base && nested) return `${base} · ${nested}`
  return base || nested
}

function warning(node) {
  if (isMissingTarget(node)) return __('No destination')
  return isNotPublished(node) ? __('Not published') : ''
}

// A selected row is darker, so its quiet text steps up to stay readable.
function mutedInk(node) {
  return selectedName.value === node.name ? 'text-ink-gray-7' : 'text-ink-gray-6'
}

function isHidden(node) {
  return !node.visible || hiddenBy.value.has(node.name)
}

async function removeEntry(node) {
  busyNode.value = node.name
  let preview
  try {
    preview = await call('get_delete_preview', { name: node.name })
  } finally {
    busyNode.value = null
  }
  if (!preview) return

  const message =
    preview.count === 1
      ? menuLive.value
        ? __('Removes this entry and 1 nested entry from your store straight away. Linked collections, products, and pages are not deleted.')
        : __('Removes this entry and 1 nested entry. Linked collections, products, and pages are not deleted.')
      : preview.count
        ? menuLive.value
          ? __('Removes this entry and {0} nested entries from your store straight away. Linked collections, products, and pages are not deleted.', [preview.count])
          : __('Removes this entry and {0} nested entries. Linked collections, products, and pages are not deleted.', [preview.count])
        : menuLive.value
          ? __('Removes this entry from the menu on your store straight away. Linked collections, products, and pages are not deleted.')
          : __('Removes this entry from the menu. Linked collections, products, and pages are not deleted.')

  dialog.danger({
    title: __('Delete "{0}"?', [preview.label]),
    message,
    confirmLabel: preview.count ? __('Delete entries') : __('Delete entry'),
    onConfirm: async () => {
      if (await mutate('delete_node', { name: node.name })) toast.success(__('Menu entry deleted'))
    },
  })
}

async function toggleVisible(node) {
  busyNode.value = node.name
  try {
    await mutate('set_visibility', { name: node.name, visible: node.visible ? 0 : 1 })
  } finally {
    busyNode.value = null
  }
}

function locateNode(name, nodes = menu.value, parentName = '') {
  for (let index = 0; index < nodes.length; index++) {
    const node = nodes[index]
    if (node.name === name) return { siblings: nodes, index, parentName }
    const found = locateNode(name, node.children, node.name)
    if (found) return found
  }
  return null
}

async function moveEntry(node, offset) {
  const location = locateNode(node.name)
  if (!location) return
  const targetIndex = location.index + offset
  if (targetIndex < 0 || targetIndex >= location.siblings.length) return

  busyNode.value = node.name
  try {
    const moved = await mutate(
      'move_node',
      { name: String(node.name), to_parent: location.parentName, target_index: targetIndex },
      location.parentName,
    )
    if (!moved) await load()
  } finally {
    busyNode.value = null
  }
}

async function reparentEntry(node, toParent) {
  const targetSiblings = toParent ? (findNode(toParent)?.children ?? []) : menu.value
  busyNode.value = node.name
  try {
    const moved = await mutate(
      'move_node',
      { name: String(node.name), to_parent: toParent, target_index: targetSiblings.length },
      toParent,
    )
    if (!moved) await load()
  } finally {
    busyNode.value = null
  }
}

function visibilityAction(node) {
  const hider = node.visible && hiddenBy.value.get(node.name)
  // Hidden from above, so the useful step is on the entry that hides it.
  if (hider) {
    return { label: __('Show "{0}"', [hider.label]), icon: 'lucide-eye', onClick: () => toggleVisible(hider) }
  }
  return {
    label: node.visible ? __('Hide from menu') : __('Show in menu'),
    icon: node.visible ? 'lucide-eye-off' : 'lucide-eye',
    onClick: () => toggleVisible(node),
  }
}

function rowActions(node) {
  const location = locateNode(node.name)
  const isFirst = !location || location.index === 0
  const isLast = !location || location.index === location.siblings.length - 1
  const moveTargets = validParentsFor(node).map((target) => ({
    label: target.label,
    icon: target.depth === 0 ? 'lucide-corner-left-up' : 'lucide-corner-down-right',
    onClick: () => reparentEntry(node, target.name),
  }))

  const options = [
    {
      label: __('Add entry inside'),
      icon: 'lucide-corner-down-right',
      disabled: !canAddChild(node),
      onClick: () => openAddDialog(node.name),
    },
    {
      label: __('Move up'),
      icon: 'lucide-arrow-up',
      disabled: isFirst,
      onClick: () => moveEntry(node, -1),
    },
    {
      label: __('Move down'),
      icon: 'lucide-arrow-down',
      disabled: isLast,
      onClick: () => moveEntry(node, 1),
    },
  ]

  if (moveTargets.length) {
    options.push({
      label: __('Move to…'),
      icon: 'lucide-folder-input',
      submenu: moveTargets,
    })
  }

  options.push(
    visibilityAction(node),
    {
      group: 'delete',
      hideLabel: true,
      options: [
        { label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: () => removeEntry(node) },
      ],
    },
  )

  return options
}
</script>

<template>
  <div class="relative flex flex-1 flex-col sm:min-h-0 lg:flex-row lg:overflow-hidden">
    <div class="flex min-w-0 flex-1 flex-col sm:min-h-0" :class="{ 'max-lg:hidden': panelOpen }">
      <slot name="header" />
      <div ref="treeContainer" class="menu-tree-pane flex min-w-0 flex-1 flex-col sm:min-h-0 sm:overflow-y-auto">
        <div v-if="loadError" class="flex flex-1 items-center justify-center px-4">
          <EmptyState
            icon="lucide-triangle-alert"
            :title="errorDetails.title"
            :description="errorDetails.description"
          >
            <template v-if="errorDetails.retryable || showBackToMenus" #actions>
              <Button
                v-if="errorDetails.retryable"
                class="touch-target"
                variant="subtle"
                theme="gray"
                :label="__('Try again')"
                @click="load(props.menuId)"
              />
              <Button
                v-if="showBackToMenus"
                class="touch-target"
                variant="subtle"
                theme="gray"
                :label="__('Back to menus')"
                :route="{ name: 'StorefrontNavigation' }"
              />
            </template>
          </EmptyState>
        </div>

        <div v-else-if="!showSkeleton && !menu.length" class="flex flex-1 items-center justify-center px-4">
          <EmptyState
            icon="lucide-list-tree"
            :title="__('No entries yet')"
            :description="isFooter ? __('Add a column, then the links inside it.') : __('Add a section, then the links inside it.')"
          >
            <template #actions>
              <Button
                class="touch-target"
                variant="solid"
                theme="gray"
                icon-left="lucide-plus"
                :label="isFooter ? __('Add column') : __('Add section')"
                @click="openAddDialog('')"
              />
            </template>
          </EmptyState>
        </div>

        <div v-else class="w-full max-w-3xl px-3 pb-12 pt-4 sm:px-5 lg:pb-24">
          <MenuTreeSkeleton v-if="showSkeleton" />

          <div v-else class="menu-fade-in">
            <div v-if="ready" class="mb-2 flex h-9 items-center justify-between gap-2 lg:h-7">
              <Button
                v-if="parentKeys.length"
                variant="ghost"
                size="sm"
                class="touch-target -ms-2 max-lg:h-9"
                :icon-left="allExpanded ? 'lucide-chevrons-down-up' : 'lucide-chevrons-up-down'"
                :label="allExpanded ? __('Collapse all') : __('Expand all')"
                @click="toggleExpandAll"
              />
              <span v-else />
              <span class="pe-1.5 text-xs text-ink-gray-6 tabular-nums lg:pe-2.5">
                <bdi>{{ entryCountLabel }}</bdi>
              </span>
            </div>

            <div class="menu-tree-wrap -ms-1.5" @keydown.capture="onTreeKeydownCapture">
              <Tree
                v-model:expanded="expandedKeys"
                :nodes="menu"
                node-key="name"
                :draggable="!isMobile"
                :move="canDrop"
                @drag-end="onDragEnd"
              >
                <template #item="{ node, level, expanded, hasChildren, toggle }">
                  <div
                    v-if="isMenuNode(node)"
                    class="relative flex min-h-8 min-w-0 flex-1 items-center gap-1.5 rounded-4 pe-1 transition-colors duration-150 max-lg:py-1"
                    :class="[
                      selectedName === node.name || highlightedName === node.name
                        ? 'bg-surface-gray-3'
                        : 'hover:bg-surface-gray-2 row-with-menu',
                      busyNode === node.name ? 'pointer-events-none opacity-60' : '',
                    ]"
                    @click.stop="selectEntry(node.name)"
                  >
                    <span
                      class="drag-handle pointer-events-none absolute hidden size-5 items-center justify-center text-ink-gray-5 transition-opacity duration-150"
                      :class="level === 1 ? '-start-4' : '-start-[2.125rem]'"
                      aria-hidden="true"
                    >
                      <span class="lucide-grip-vertical size-3.5" />
                    </span>

                    <button
                      v-if="hasChildren"
                      type="button"
                      data-slot="toggle"
                      class="relative flex size-6 shrink-0 items-center justify-center rounded-4 text-ink-gray-6 hover:bg-surface-gray-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
                      :aria-label="expanded ? __('Collapse') : __('Expand')"
                      tabindex="-1"
                      @click.stop="toggle()"
                    >
                      <span
                        class="lucide-chevron-right size-3.5 transition-transform duration-150 motion-reduce:transition-none"
                        :class="expanded ? 'rotate-90' : 'rtl:rotate-180'"
                        aria-hidden="true"
                      />
                    </button>
                    <span v-else class="size-6 shrink-0" aria-hidden="true" />

                    <button
                      type="button"
                      tabindex="-1"
                      :data-entry-name="node.name"
                      :aria-current="selectedName === node.name ? 'true' : undefined"
                      class="entry-main min-w-0 flex-1 text-start transition-colors duration-150 focus-visible:rounded-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
                      @click.stop="selectEntry(node.name)"
                    >
                      <span class="flex min-w-0 items-center gap-1.5">
                        <span
                          class="truncate"
                          :title="node.label"
                          :class="[
                            level === 1 ? 'text-base-medium' : 'text-base',
                            isHidden(node) ? mutedInk(node) : level === 1 ? 'text-ink-gray-9' : 'text-ink-gray-8',
                          ]"
                        >
                          <bdi>{{ node.label }}</bdi>
                        </span>
                        <Tooltip v-if="!node.visible" :text="__('Hidden from menu')">
                          <span
                            class="lucide-eye-off size-3.5 shrink-0"
                            :class="mutedInk(node)"
                            role="img"
                            :aria-label="__('Hidden')"
                          />
                        </Tooltip>
                        <span v-else-if="isHidden(node)" class="sr-only">{{ __('Hidden') }}</span>
                      </span>
                      <span
                        v-if="targetSummary(node, hasChildren && !expanded) || warning(node)"
                        class="flex min-w-0 items-center gap-1.5 text-xs tabular-nums"
                        :class="mutedInk(node)"
                      >
                        <span
                          v-if="targetSummary(node, hasChildren && !expanded)"
                          class="entry-destination truncate"
                          :title="targetSummary(node, hasChildren && !expanded)"
                        >
                          <bdi>{{ targetSummary(node, hasChildren && !expanded) }}</bdi>
                        </span>
                        <Tooltip v-if="warning(node)" :text="isIconOnly ? warning(node) : ''">
                          <span class="flex shrink-0 items-center gap-1 text-ink-amber-8">
                            <span class="lucide-triangle-alert size-3.5" aria-hidden="true" />
                            <span class="entry-warning">{{ warning(node) }}</span>
                          </span>
                        </Tooltip>
                      </span>
                    </button>

                    <span
                      data-row-actions
                      class="row-action-wrap inline-flex shrink-0 transition-opacity duration-150"
                      :class="{ 'row-action-visible': selectedName === node.name }"
                      @click.stop
                    >
                      <Dropdown align="end" :offset="6" :options="rowActions(node)">
                        <Button
                          variant="ghost"
                          tabindex="-1"
                          class="relative !size-7 shrink-0"
                          :aria-label="__('Entry actions')"
                        >
                          <template #icon>
                            <span class="lucide-ellipsis size-4 text-ink-gray-6" aria-hidden="true" />
                          </template>
                        </Button>
                      </Dropdown>
                    </span>
                  </div>
                </template>
              </Tree>
            </div>
          </div>
        </div>
      </div>
    </div>

    <Transition :name="isDesktop ? 'commera-menu-panel' : ''" @before-enter="placePanel" @before-leave="holdOpacity">
      <aside
        v-if="panelOpen"
        :aria-label="settingsOpen ? __('Menu settings') : __('Entry details')"
        class="relative flex w-full flex-1 shrink-0 flex-col bg-surface-base sm:min-h-0 lg:w-[var(--panel-width)] lg:flex-initial lg:border-s lg:border-outline-gray-2"
        :style="{ '--panel-width': `${panelWidth}px` }"
      >
        <div
          v-if="canResize"
          role="separator"
          aria-orientation="vertical"
          tabindex="0"
          :aria-label="__('Resize panel')"
          :aria-valuenow="panelWidth"
          :aria-valuetext="__('{0} pixels', [panelWidth])"
          :aria-valuemin="PANEL_MIN_WIDTH"
          :aria-valuemax="maxAllowedWidth"
          class="group absolute inset-y-0 -start-1.5 z-10 hidden w-3 cursor-col-resize touch-none items-center justify-center focus:outline-none lg:flex"
          @pointerdown="startResize"
          @pointermove="resize"
          @pointerup="stopResize"
          @pointercancel="stopResize"
          @dblclick="setPanelWidth(PANEL_DEFAULT_WIDTH)"
          @keydown.left.prevent="stepResize(PANEL_STEP)"
          @keydown.right.prevent="stepResize(-PANEL_STEP)"
          @keydown.home.prevent="setPanelWidth(PANEL_MIN_WIDTH)"
          @keydown.end.prevent="setPanelWidth(maxAllowedWidth)"
        >
          <span
            class="h-8 w-1 rounded-full bg-surface-gray-4 opacity-40 transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100"
          />
        </div>

        <MenuSettings v-if="settingsOpen" @close="closePanel" />
        <NavInspector
          v-else-if="selected"
          :hidden-by="hiddenBy.get(selected.name)"
          @add="(entry) => openAddDialog(entry.name)"
          @close="closePanel"
          @remove="removeEntry"
          @show="toggleVisible"
        />
      </aside>
    </Transition>

    <AddMenuEntryDialog v-model:open="addingOpen" :title="addTitle" :saving="adding" @add="saveEntry" />
  </div>
</template>

<style scoped>
.menu-tree-pane {
  container-type: inline-size;
}

.menu-tree-wrap :deep(.frappe-tree) {
  --tree-row-height: 36px;
  --tree-indent: 24px;
}

/* The destination sits under the label, and beside it once the pane has room for both. Its column
   starts at one line for every level, and stays there when the details panel opens. */
.menu-tree-wrap {
  --entry-depth: 0;
}

.menu-tree-wrap :deep([aria-level='2']) {
  --entry-depth: 1;
}

.menu-tree-wrap :deep([aria-level='3']) {
  --entry-depth: 2;
}

.menu-tree-wrap :deep([aria-level='4']) {
  --entry-depth: 3;
}

.entry-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

@container (min-width: 470px) {
  .entry-main {
    display: grid;
    grid-template-columns: calc(14rem - var(--entry-depth) * var(--tree-indent)) minmax(0, 1fr);
    align-items: center;
    column-gap: 0.75rem;
  }
}

.menu-tree-wrap :deep(.frappe-tree > li + li) {
  margin-top: 0.375rem;
}

.menu-tree-wrap :deep([data-slot='row']) {
  padding-inline: 0;
  height: auto;
  min-height: var(--_tree-row-height);
}

.menu-tree-wrap :deep([role='treeitem']:focus-visible > [data-slot='row']) {
  @apply rounded-4;
  outline: var(--focus-outline-default);
  outline-offset: 1px;
}

/* Beside an open panel a mouse keeps one-line rows, so the entry just clicked stays under the pointer. */
@media (min-width: 1024px) and (not (pointer: coarse)) {
  @container (max-width: 469.98px) {
    .entry-main {
      flex-direction: row;
      align-items: center;
      gap: 0.375rem;
    }

    .entry-destination {
      display: none;
    }

    .entry-warning {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
    }
  }
}

@media (max-width: 1023.98px), (pointer: coarse) {
  .menu-tree-wrap :deep(.frappe-tree) {
    --tree-row-height: 44px;
  }

  .menu-tree-wrap :deep([data-slot='toggle'])::after,
  .menu-tree-wrap :deep([data-row-actions] button)::after {
    content: '';
    position: absolute;
    inset: -0.625rem;
  }

  .menu-tree-wrap :deep([data-row-actions] button) {
    width: 2.25rem !important;
    height: 2.25rem !important;
  }

  .menu-tree-wrap :deep([data-row-actions] button)::after {
    inset: -0.25rem;
  }
}

/* Row menus open in the body, outside this page's element. */
@media (pointer: coarse) {
  :global(body:has(.menu-tree-pane) [role='menuitem'] > [data-slot='item-list-row']) {
    min-height: 44px;
  }
}

.row-with-menu:has([data-row-actions] [aria-expanded='true']) {
  @apply bg-surface-gray-2;
}

@media (hover: hover) and (pointer: fine) {
  .drag-handle {
    display: inline-flex;
    opacity: 0;
  }

  .row-action-wrap {
    opacity: 0;
  }

  .menu-tree-wrap :deep([data-slot='row']:hover) .drag-handle,
  .menu-tree-wrap :deep([data-slot='row']:focus-within) .drag-handle,
  .menu-tree-wrap :deep([role='treeitem']:focus-visible > [data-slot='row']) .drag-handle,
  .menu-tree-wrap :deep([data-slot='row']:hover) .row-action-wrap,
  .menu-tree-wrap :deep([data-slot='row']:focus-within) .row-action-wrap,
  .menu-tree-wrap :deep([role='treeitem']:focus-visible > [data-slot='row']) .row-action-wrap,
  .row-action-wrap.row-action-visible,
  .row-action-wrap:has([aria-expanded='true']) {
    opacity: 1;
  }
}
</style>

<style>
.menu-fade-in {
  animation: menu-fade-in 140ms cubic-bezier(0.23, 1, 0.32, 1) backwards;
}

@keyframes menu-fade-in {
  from {
    opacity: 0;
  }
}

/* Fades into the space the tree has just given up. Leaves solid, over the tree that has already taken
   its width back, so nothing shows through. */
.commera-menu-panel-enter-active {
  transition: opacity 140ms cubic-bezier(0.23, 1, 0.32, 1);
}

.commera-menu-panel-enter-from {
  opacity: var(--panel-from-opacity, 0);
}

aside.commera-menu-panel-leave-active {
  position: absolute;
  inset-block: 0;
  inset-inline-end: 0;
  pointer-events: none;
}

.commera-fade-enter-active {
  transition: opacity 140ms cubic-bezier(0.23, 1, 0.32, 1);
}

.commera-fade-leave-active {
  transition: opacity 100ms cubic-bezier(0.23, 1, 0.32, 1);
}

.commera-fade-enter-from,
.commera-fade-leave-to {
  opacity: 0;
}

@media (prefers-reduced-motion: no-preference) {
  .commera-menu-panel-enter-active {
    transition:
      opacity 160ms cubic-bezier(0.23, 1, 0.32, 1),
      transform 220ms cubic-bezier(0.23, 1, 0.32, 1);
  }

  .commera-menu-panel-leave-active {
    transition: transform 160ms cubic-bezier(0.23, 1, 0.32, 1);
  }

  .commera-menu-panel-enter-from {
    transform: translateX(var(--panel-from, 1.5rem));
  }

  .commera-menu-panel-enter-from:dir(rtl) {
    transform: translateX(var(--panel-from, -1.5rem));
  }

  .commera-menu-panel-leave-to {
    transform: translateX(100%);
  }

  .commera-menu-panel-leave-to:dir(rtl) {
    transform: translateX(-100%);
  }
}
</style>

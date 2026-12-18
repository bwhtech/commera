<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { onKeyStroke, useMediaQuery, useWindowSize } from '@vueuse/core'
import { usePageQuery } from '../../utils/pageWidth'
import { Button, Dropdown, Skeleton, Tooltip, Tree, dialog, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import AddMenuEntryDialog from './AddMenuEntryDialog.vue'
import MenuSettings from './MenuSettings.vue'
import NavInspector from './NavInspector.vue'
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

const isMobile = useIsMobile()
const isDesktop = usePageQuery('(min-width: 1024px)')
const prefersReducedMotion = useMediaQuery('(prefers-reduced-motion: reduce)')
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

const visibleEntries = computed(() => {
  const expanded = new Set(expandedKeys.value)
  let count = 0
  const walk = (nodes) => {
    for (const node of nodes) {
      count += 1
      if (node.children?.length && expanded.has(node.name)) walk(node.children)
    }
  }
  walk(menu.value)
  return count
})

const entryCountLabel = computed(() => {
  if (visibleEntries.value < totalEntries.value) {
    return __('{0} of {1} shown', [visibleEntries.value, totalEntries.value])
  }
  return totalEntries.value === 1 ? __('1 entry') : __('{0} entries', [totalEntries.value])
})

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

const hiddenByParent = computed(() => {
  const names = new Set()
  const walk = (nodes, parentHidden) => {
    for (const node of nodes) {
      if (parentHidden) names.add(node.name)
      walk(node.children ?? [], parentHidden || !node.visible)
    }
  }
  walk(menu.value, false)
  return names
})

const allExpanded = computed(() => parentKeys.value.every((key) => expandedKeys.value.includes(key)))

function toggleExpandAll() {
  expandedKeys.value = allExpanded.value ? [] : [...parentKeys.value]
}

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
    description: __('Something went wrong while loading this menu.'),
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
  Math.min(PANEL_MAX_WIDTH, Math.max(PANEL_MIN_WIDTH, windowWidth.value - 640)),
)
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
let lastSelectedKey = null

function scrollHost() {
  return isDesktop.value
    ? treeContainer.value
    : document.querySelector('[data-slot="mobile-shell-scroll"]')
}

watch(panelOpen, async (open, wasOpen) => {
  if (isDesktop.value) return
  if (open && !wasOpen) {
    savedTreeScrollTop.value = scrollHost()?.scrollTop ?? 0
    await nextTick()
    scrollHost()?.scrollTo({ top: 0 })
  } else if (!open && wasOpen) {
    await nextTick()
    scrollHost()?.scrollTo({ top: savedTreeScrollTop.value })
    if (lastSelectedKey) {
      treeContainer.value
        ?.querySelector(`[role="treeitem"]:has([data-entry-name="${CSS.escape(lastSelectedKey)}"])`)
        ?.focus({ preventScroll: true })
    }
  }
})

async function closePanel() {
  if (!(await guardDirty())) return
  const focusKey = selectedName.value || lastSelectedKey
  selectedName.value = null
  settingsOpen.value = false
  if (focusKey && isDesktop.value) {
    await nextTick()
    treeContainer.value
      ?.querySelector(`[role="treeitem"]:has([data-entry-name="${CSS.escape(focusKey)}"])`)
      ?.focus({ preventScroll: true })
  }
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
    return parent ? __('Add to {0}', [parent.label]) : __('Add entry')
  }
  return isFooter.value ? __('Add column') : __('Add section')
})

async function selectEntry(name) {
  if (selectedName.value === name && !settingsOpen.value) return
  if (!(await guardDirty())) return
  lastSelectedKey = name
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
  if (node.link_type === 'Item Group') {
    const total = node.item_groups?.length ?? 0
    if (total) base = total === 1 ? __('1 linked group') : __('{0} linked groups', [total])
  } else if (node.link_type === 'Collection') {
    base = node.link_label ? __('Collection · {0}', [node.link_label]) : __('Collection')
  } else if (node.link_type === 'Product') {
    base = node.link_label ? __('Product · {0}', [node.link_label]) : __('Product')
  } else if (node.link_type === 'Page') {
    base = node.link_label ? __('Page · {0}', [node.link_label]) : __('Page')
  } else if (node.link_type === 'Brand') {
    base = node.brand ? __('Brand · {0}', [node.brand]) : __('Brand')
  } else if (node.link_type === 'URL') {
    base = node.url || __('Custom URL')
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

async function removeEntry(node) {
  busyNode.value = node.name
  let preview
  try {
    preview = await call('get_delete_preview', { name: node.name })
  } finally {
    busyNode.value = null
  }
  if (!preview) return

  dialog.danger({
    title: __('Delete "{0}"?', [preview.label]),
    message:
      preview.count === 1
        ? __('This also removes 1 entry nested inside it. Products are not deleted.')
        : preview.count
          ? __('This also removes {0} entries nested inside it. Products are not deleted.', [preview.count])
          : __('Products are not deleted, only this menu entry.'),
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
    {
      label: node.visible ? __('Hide from menu') : __('Show in menu'),
      icon: node.visible ? 'lucide-eye-off' : 'lucide-eye',
      onClick: () => toggleVisible(node),
    },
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
  <div class="flex flex-1 flex-col sm:min-h-0 lg:flex-row lg:overflow-hidden">
    <div
      ref="treeContainer"
      class="flex min-w-0 flex-1 flex-col sm:overflow-y-auto"
      :class="{ 'max-lg:hidden': panelOpen }"
    >
      <div v-if="loadError" class="flex flex-1 items-center justify-center px-4">
        <EmptyState
          icon="lucide-triangle-alert"
          :title="errorDetails.title"
          :description="errorDetails.description"
        >
          <template #actions>
            <Button
              v-if="errorDetails.retryable"
              variant="solid"
              theme="gray"
              icon-left="lucide-refresh-cw"
              :label="__('Try again')"
              @click="load(props.menuId)"
            />
            <Button
              :variant="errorDetails.retryable ? 'subtle' : 'solid'"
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
          <Button
            variant="solid"
            theme="gray"
            icon-left="lucide-plus"
            :label="isFooter ? __('Add column') : __('Add section')"
            @click="openAddDialog('')"
          />
        </EmptyState>
      </div>

      <div v-else class="w-full max-w-3xl px-3 pb-12 pt-4 sm:px-6 lg:pb-24">
        <Transition name="commera-fade" mode="out-in">
          <div
            v-if="showSkeleton"
            key="skeleton"
            role="status"
            aria-busy="true"
            :aria-label="__('Loading menu')"
            class="sm:ps-5"
          >
            <div class="mb-2 flex h-7 items-center justify-between pe-1.5">
              <Skeleton class="h-4 w-24 rounded-4" />
              <Skeleton class="h-3.5 w-24 rounded-4" />
            </div>
            <div
              v-for="(row, index) in [
                { indent: '', width: 'w-28', summary: true },
                { indent: 'ps-6', width: 'w-36', summary: false },
                { indent: 'ps-6', width: 'w-32', summary: false },
                { indent: 'mt-1.5', width: 'w-24', summary: true },
                { indent: 'ps-6', width: 'w-36', summary: false },
                { indent: 'ps-6', width: 'w-28', summary: false },
              ]"
              :key="index"
              class="flex h-9 items-center gap-1.5 max-sm:h-11"
              :class="row.indent"
            >
              <Skeleton class="size-6 shrink-0 rounded-4" />
              <Skeleton class="h-4 rounded-4" :class="row.width" />
              <Skeleton v-if="row.summary" class="ms-auto me-10 h-3.5 w-20 shrink-0 rounded-4 max-sm:hidden" />
            </div>
          </div>

          <div v-else key="tree">
            <div v-if="ready" class="mb-2 flex min-h-7 items-center justify-between gap-2 pe-1.5 sm:ps-5">
              <Button
                v-if="parentKeys.length"
                variant="ghost"
                size="sm"
                class="-ms-1.5 max-sm:h-9"
                :icon-left="allExpanded ? 'lucide-chevrons-down-up' : 'lucide-chevrons-up-down'"
                :label="allExpanded ? __('Collapse all') : __('Expand all')"
                @click="toggleExpandAll"
              />
              <span v-else />
              <span class="text-xs text-ink-gray-6 tabular-nums">
                <bdi>{{ entryCountLabel }}</bdi>
              </span>
            </div>

            <div class="menu-tree-wrap sm:ps-5" @keydown.capture="onTreeKeydownCapture">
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
                    class="relative flex min-h-full min-w-0 flex-1 items-center gap-1.5 rounded-5 pe-1 transition-colors duration-150 max-sm:py-1.5"
                    :class="[
                      selectedName === node.name || highlightedName === node.name
                        ? 'bg-surface-gray-2'
                        : 'hover:bg-surface-gray-1',
                      busyNode === node.name ? 'pointer-events-none opacity-60' : '',
                    ]"
                    @click.stop="selectEntry(node.name)"
                  >
                    <span
                      class="drag-handle pointer-events-none absolute -start-5 hidden size-5 items-center justify-center rounded-4 bg-surface-base text-ink-gray-4 transition-opacity duration-150"
                      aria-hidden="true"
                    >
                      <span class="lucide-grip-vertical size-3.5" />
                    </span>

                    <button
                      v-if="hasChildren"
                      type="button"
                      data-slot="toggle"
                      class="relative flex size-6 shrink-0 items-center justify-center rounded-4 text-ink-gray-6 hover:bg-surface-gray-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 max-sm:after:absolute max-sm:after:-inset-2.5 max-sm:after:content-['']"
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
                      class="min-w-0 flex-1 py-0.5 text-start transition-colors duration-150 focus-visible:rounded-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5"
                      @click.stop="selectEntry(node.name)"
                    >
                      <span
                        class="block truncate text-base"
                        :class="[
                          level === 1 ? 'font-medium' : 'font-normal',
                          node.visible && !hiddenByParent.has(node.name)
                            ? level === 1
                              ? 'text-ink-gray-9'
                              : 'text-ink-gray-8'
                            : 'text-ink-gray-4',
                        ]"
                      >
                        <bdi>{{ node.label }}</bdi>
                      </span>
                      <span
                        v-if="targetSummary(node, hasChildren && !expanded)"
                        class="block truncate text-xs text-ink-gray-6 tabular-nums sm:hidden"
                      >
                        <bdi>{{ targetSummary(node, hasChildren && !expanded) }}</bdi>
                      </span>
                    </button>

                    <div class="ms-2 flex shrink-0 items-center gap-2">
                      <span
                        v-if="targetSummary(node, hasChildren && !expanded)"
                        class="hidden max-w-48 truncate text-xs text-ink-gray-6 tabular-nums sm:inline"
                        :title="targetSummary(node, hasChildren && !expanded)"
                      >
                        <bdi>{{ targetSummary(node, hasChildren && !expanded) }}</bdi>
                      </span>

                      <Tooltip v-if="isMissingTarget(node)" :text="__('No destination picked yet')">
                        <span
                          class="lucide-triangle-alert size-3.5 shrink-0 text-ink-amber-6"
                          role="img"
                          :aria-label="__('Missing destination')"
                        />
                      </Tooltip>
                      <Tooltip v-else-if="isNotPublished(node)" :text="__('Not published — hidden on your store')">
                        <span
                          class="lucide-triangle-alert size-3.5 shrink-0 text-ink-amber-6"
                          role="img"
                          :aria-label="__('Not published')"
                        />
                      </Tooltip>

                      <Tooltip v-if="!node.visible" :text="__('Hidden from menu')">
                        <span
                          class="lucide-eye-off size-3.5 shrink-0 text-ink-gray-5"
                          role="img"
                          :aria-label="__('Hidden')"
                        />
                      </Tooltip>
                      <Tooltip
                        v-else-if="hiddenByParent.has(node.name)"
                        :text="__('Hidden because a parent section is hidden')"
                      >
                        <span
                          class="lucide-eye-off size-3.5 shrink-0 text-ink-gray-4"
                          role="img"
                          :aria-label="__('Hidden')"
                        />
                      </Tooltip>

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
                            class="relative !size-7 shrink-0 max-sm:!size-9 max-sm:after:absolute max-sm:after:-inset-1 max-sm:after:content-['']"
                            :aria-label="__('Entry actions')"
                          >
                            <template #icon>
                              <span class="lucide-ellipsis size-4 text-ink-gray-6" aria-hidden="true" />
                            </template>
                          </Button>
                        </Dropdown>
                      </span>
                    </div>
                  </div>
                </template>
              </Tree>
            </div>
          </div>
        </Transition>
      </div>
    </div>

    <Transition :name="isDesktop ? 'commera-menu-panel' : ''">
      <aside
        v-if="panelOpen"
        :aria-label="settingsOpen ? __('Menu settings') : __('Entry details')"
        class="relative flex w-full flex-1 shrink-0 flex-col bg-surface-base sm:min-h-0 lg:w-[var(--panel-width)] lg:flex-initial lg:border-s lg:border-outline-gray-2"
        :style="{ '--panel-width': `${panelWidth}px` }"
      >
        <div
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

        <Transition name="commera-panel-swap" mode="out-in">
          <MenuSettings v-if="settingsOpen" key="settings" @close="closePanel" />
          <NavInspector
            v-else-if="selected"
            key="inspector"
            :hidden-by-parent="hiddenByParent.has(selected.name)"
            @close="closePanel"
            @remove="removeEntry"
          />
        </Transition>
      </aside>
    </Transition>

    <AddMenuEntryDialog v-model:open="addingOpen" :title="addTitle" :saving="adding" @add="saveEntry" />
  </div>
</template>

<style scoped>
.menu-tree-wrap :deep(.frappe-tree) {
  --tree-row-height: 36px;
  --tree-indent: 24px;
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
  @apply rounded-5;
  outline: var(--focus-outline-default);
  outline-offset: 1px;
}

@media (max-width: 639.98px) {
  .menu-tree-wrap :deep(.frappe-tree) {
    --tree-row-height: 44px;
  }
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
.commera-menu-panel-enter-active {
  transition: opacity 180ms cubic-bezier(0.23, 1, 0.32, 1);
}

.commera-menu-panel-leave-active {
  transition: opacity 130ms ease-in;
}

.commera-menu-panel-enter-from,
.commera-menu-panel-leave-to {
  opacity: 0;
}

.commera-panel-swap-enter-active,
.commera-fade-enter-active {
  transition: opacity 140ms cubic-bezier(0.23, 1, 0.32, 1);
}

.commera-panel-swap-leave-active,
.commera-fade-leave-active {
  transition: opacity 100ms ease-in;
}

.commera-panel-swap-enter-from,
.commera-panel-swap-leave-to,
.commera-fade-enter-from,
.commera-fade-leave-to {
  opacity: 0;
}

@media (prefers-reduced-motion: no-preference) {
  .commera-menu-panel-enter-active {
    transition:
      opacity 180ms cubic-bezier(0.23, 1, 0.32, 1),
      transform 180ms cubic-bezier(0.23, 1, 0.32, 1);
  }

  .commera-menu-panel-leave-active {
    transition:
      opacity 130ms ease-in,
      transform 130ms ease-in;
  }

  .commera-menu-panel-enter-from,
  .commera-menu-panel-leave-to {
    transform: translateX(0.5rem);
  }

  .commera-menu-panel-enter-from:dir(rtl),
  .commera-menu-panel-leave-to:dir(rtl) {
    transform: translateX(-0.5rem);
  }

  .commera-panel-swap-enter-active {
    transition:
      opacity 140ms cubic-bezier(0.23, 1, 0.32, 1),
      transform 140ms cubic-bezier(0.23, 1, 0.32, 1);
  }

  .commera-panel-swap-enter-from {
    transform: translateY(0.25rem);
  }
}
</style>

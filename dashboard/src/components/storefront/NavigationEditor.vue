<script setup>
import { computed, onMounted, ref } from 'vue'
import { onKeyStroke } from '@vueuse/core'
import { Button, Dropdown, Skeleton, Tooltip, Tree, dialog, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import AddMenuEntryDialog from './AddMenuEntryDialog.vue'
import NavInspector from './NavInspector.vue'
import { useNavMenu } from '../../data/navMenu'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'

const props = defineProps({
  menuId: { type: String, required: true },
})

const {
  menu,
  menuName,
  menuType,
  expandedKeys,
  loadError,
  selected,
  selectedName,
  settingsOpen,
  findNode,
  loading,
  load,
  call,
  mutate,
  depthOf,
  canNest,
} = useNavMenu()

const isFooter = computed(() => menuType.value === 'Footer')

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

onMounted(() => load(props.menuId))

// Tree takes no generic, so its slot, move and drag-end nodes arrive as its opaque
// shape and are tracked by key.
function isMenuNode(node) {
  return findNode(String(node.name)) !== null
}

// Tree already rejects dropping onto itself or into its own descendant; only the
// depth question is left.
function canDrop({ node, target, position }) {
  if (!isMenuNode(node)) return false
  const targetDepth = depthOf(String(target.name))
  const parentDepth = position === 'inside' ? targetDepth : targetDepth - 1
  return canNest(node, parentDepth)
}

async function onDragEnd(info) {
  if (!info) return

  const toParent = info.to === null ? '' : String(info.to)
  const moved = await mutate(
    'move_node',
    { name: String(info.node.name), to_parent: toParent, target_index: info.newIndex },
    toParent,
  )
  if (!moved) await load()
}

const PANEL_WIDTH_KEY = 'commera-menu-panel-width'
const PANEL_MIN_WIDTH = 320
const PANEL_MAX_WIDTH = 640
const PANEL_STEP = 32

function readPanelWidth() {
  try {
    return Number(window.localStorage.getItem(PANEL_WIDTH_KEY)) || 384
  } catch {
    return 384
  }
}

const panelWidth = ref(readPanelWidth())
let resizeStart = null

function setPanelWidth(width) {
  panelWidth.value = Math.min(PANEL_MAX_WIDTH, Math.max(PANEL_MIN_WIDTH, Math.round(width)))
  try {
    window.localStorage.setItem(PANEL_WIDTH_KEY, String(panelWidth.value))
  } catch {}
}

// The handle sits on the panel's inline-start edge, so dragging toward the tree widens it in either direction.
function startResize(event) {
  const direction = document.documentElement.dir === 'rtl' ? -1 : 1
  resizeStart = { x: event.clientX, width: panelWidth.value, direction }
  event.currentTarget.setPointerCapture(event.pointerId)
}

function resize(event) {
  if (!resizeStart) return
  setPanelWidth(resizeStart.width + (resizeStart.x - event.clientX) * resizeStart.direction)
}

function stopResize() {
  resizeStart = null
}

onKeyStroke('Escape', () => {
  if (!(selectedName.value || settingsOpen.value) || document.querySelector('[role="dialog"]')) return
  selectedName.value = null
  settingsOpen.value = false
})

const addingUnder = ref(null)
const addingOpen = ref(false)
const adding = ref(false)
const addTitle = computed(() => {
  if (addingUnder.value) return __('Add an entry inside')
  return isFooter.value ? __('Add a column') : __('Add a menu section')
})

function selectEntry(name) {
  settingsOpen.value = false
  selectedName.value = name
}

function addEntry(parent = '') {
  addingUnder.value = parent
  addingOpen.value = true
}

async function saveEntry(entry) {
  const parent = addingUnder.value
  adding.value = true
  try {
    const added = await mutate('add_node', { menu: menuName.value, parent, ...entry }, parent)
    if (!added) return
    addingOpen.value = false
    toast.success(__('Menu entry added'))
  } finally {
    adding.value = false
  }
}

function groupCount(node) {
  const total = node.link_type === 'Item Group' ? node.item_groups.length : 0
  if (!total) return ''
  return total === 1 ? __('1 group') : __('{0} groups', [total])
}

async function removeEntry(node) {
  const preview = await call('get_delete_preview', { name: node.name })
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
  await mutate('set_visibility', { name: node.name, visible: node.visible ? 0 : 1 })
}

// Same shape Tree's own drag-end path uses (onDragEnd above) — the touch-friendly
// fallback for reordering, since HTML5 drag-and-drop never fires on a phone.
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

  const moved = await mutate(
    'move_node',
    { name: String(node.name), to_parent: location.parentName, target_index: targetIndex },
    location.parentName,
  )
  if (!moved) await load()
}

function rowActions(node) {
  const location = locateNode(node.name)
  const isFirst = !location || location.index === 0
  const isLast = !location || location.index === location.siblings.length - 1

  return [
    { label: __('Add entry inside'), icon: 'lucide-corner-down-right', onClick: () => addEntry(node.name) },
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
    {
      label: node.visible ? __('Hide from menu') : __('Show in menu'),
      icon: node.visible ? 'lucide-eye-off' : 'lucide-eye',
      onClick: () => toggleVisible(node),
    },
    {
      group: __('Danger'),
      options: [
        { label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: () => removeEntry(node) },
      ],
    },
  ]
}

</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col max-lg:overflow-y-auto">
    <div class="flex shrink-0 items-center justify-end gap-2 px-3 pt-5 sm:px-5">
      <Button
        v-if="parentKeys.length"
        class="me-auto"
        variant="ghost"
        :icon-left="allExpanded ? 'lucide-chevrons-down-up' : 'lucide-chevrons-up-down'"
        :label="allExpanded ? __('Collapse all') : __('Expand all')"
        @click="toggleExpandAll"
      />
      <Button icon-left="lucide-plus" :label="isFooter ? __('Add column') : __('Add section')" @click="addEntry('')" />
    </div>

    <div class="mt-3 lg:flex lg:min-h-0 lg:flex-1">
      <div class="min-w-0 flex-1 px-3 pb-32 sm:px-5 lg:overflow-y-auto">
        <div v-if="loading && !menu.length" aria-hidden="true">
          <div
            v-for="(row, index) in [
              { indent: '', width: 'w-32' },
              { indent: 'ps-6', width: 'w-40' },
              { indent: 'ps-6', width: 'w-28' },
              { indent: '', width: 'w-36' },
              { indent: 'ps-6', width: 'w-24' },
              { indent: '', width: 'w-32' },
            ]"
            :key="index"
            class="flex h-8 items-center gap-2"
            :class="row.indent"
          >
            <Skeleton class="h-4 rounded-4" :class="row.width" />
            <Skeleton class="ms-auto h-3.5 w-10 shrink-0 rounded-4" />
          </div>
        </div>

        <EmptyState
          v-else-if="loadError"
          icon="lucide-triangle-alert"
          :title="__('Could not load your menu')"
          :description="errorMessage(loadError)"
        />

        <EmptyState
          v-else-if="!menu.length"
          icon="lucide-list-tree"
          :title="__('No entries yet')"
          :description="isFooter ? __('Add a column, then the links inside it.') : __('Add a section, then the entries inside it.')"
        >
          <Button
            variant="subtle"
            theme="gray"
            :label="isFooter ? __('Add column') : __('Add section')"
            @click="addEntry('')"
          />
        </EmptyState>

        <Tree
          v-else
          v-model:expanded="expandedKeys"
          :nodes="menu"
          node-key="name"
          draggable
          :move="canDrop"
          @drag-end="onDragEnd"
        >
          <template #item-label="{ node }">
            <button
              v-if="isMenuNode(node)"
              type="button"
              class="min-w-0 flex-1 truncate text-start text-base"
              :class="[
                node.visible && !hiddenByParent.has(node.name) ? 'text-ink-gray-8' : 'text-ink-gray-4',
                selectedName === node.name ? 'font-medium' : '',
              ]"
              @click.stop="selectEntry(node.name)"
            >
              {{ node.label }}
            </button>
          </template>

          <template #item-suffix="{ node }">
            <div v-if="isMenuNode(node)" class="flex items-center gap-2">
              <span class="w-16 shrink-0 text-end text-sm text-ink-gray-5">{{ groupCount(node) }}</span>
              <Tooltip v-if="!node.visible" :text="__('Hidden')">
                <span class="lucide-eye-off size-4 shrink-0 text-ink-gray-4" role="img" :aria-label="__('Hidden')" />
              </Tooltip>
              <span @click.stop>
                <Dropdown :options="rowActions(node)">
                  <Button variant="ghost" class="!size-5 shrink-0" :aria-label="__('Entry actions')">
                    <template #icon>
                      <span class="lucide-ellipsis size-4 text-ink-gray-5" aria-hidden="true" />
                    </template>
                  </Button>
                </Dropdown>
              </span>
            </div>
          </template>
        </Tree>
      </div>

      <!-- Mounts on selection, so the entrance plays once per open; switching entries keeps it still. -->
      <aside
        v-if="selected"
        class="entry-panel relative flex shrink-0 flex-col border-t border-outline-gray-1 lg:w-[var(--panel-width)] lg:border-s lg:border-t-0"
        :style="{ '--panel-width': `${panelWidth}px` }"
      >
        <div
          role="separator"
          aria-orientation="vertical"
          tabindex="0"
          :aria-label="__('Resize panel')"
          :aria-valuenow="panelWidth"
          :aria-valuemin="PANEL_MIN_WIDTH"
          :aria-valuemax="PANEL_MAX_WIDTH"
          class="group absolute inset-y-0 -start-1.5 z-10 hidden w-3 cursor-col-resize touch-none items-center justify-center focus:outline-none lg:flex"
          @pointerdown="startResize"
          @pointermove="resize"
          @pointerup="stopResize"
          @pointercancel="stopResize"
          @keydown.left.prevent="setPanelWidth(panelWidth + PANEL_STEP)"
          @keydown.right.prevent="setPanelWidth(panelWidth - PANEL_STEP)"
        >
          <span
            class="h-8 w-1 rounded-full bg-surface-gray-4 opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100"
          />
        </div>
        <NavInspector @remove="removeEntry" />
      </aside>
    </div>

    <AddMenuEntryDialog v-model:open="addingOpen" :title="addTitle" :saving="adding" @add="saveEntry" />
  </div>
</template>

<style scoped>
.entry-panel {
  transition: opacity 150ms ease;
}

@starting-style {
  .entry-panel {
    opacity: 0;
  }
}

@media (prefers-reduced-motion: no-preference) {
  .entry-panel {
    transition:
      opacity 200ms cubic-bezier(0.23, 1, 0.32, 1),
      transform 200ms cubic-bezier(0.23, 1, 0.32, 1);
  }

  @starting-style {
    .entry-panel {
      transform: translateX(0.5rem);
    }

    :global([dir='rtl']) .entry-panel {
      transform: translateX(-0.5rem);
    }
  }
}
</style>

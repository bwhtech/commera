import { computed, ref } from 'vue'
import { createAdminCaller } from './adminCaller'
import { confirmLeave } from '../utils/confirmLeave'
import { __ } from './translation'

const menu = ref([])
const menuName = ref(null)
const menuTitle = ref('')
const menuType = ref('')
const menuLive = ref(false)
const maxDepth = ref(0)
const selectedName = ref(null)
const settingsOpen = ref(false)
const expandedKeys = ref([])
const loaded = ref(false)
const inspectorDirty = ref(false)
// The label as typed, so the header names the entry the same way before and after a save.
const draftLabel = ref('')
const addingUnder = ref('')
const addingOpen = ref(false)
const savedTreeScrollTop = ref(0)
const settingsSaveState = ref('idle')
let loadVersion = 0

// Keeps a failed read distinct from an empty menu.
const loadError = ref(null)

const { attempt, call, loading } = createAdminCaller('menus.')

function walk(nodes, visit, depth = 1) {
  for (const node of nodes) {
    visit(node, depth)
    walk(node.children, visit, depth + 1)
  }
}

const nodeMap = computed(() => {
  const map = new Map()
  walk(menu.value, (node, depth) => map.set(node.name, { node, depth }))
  return map
})

function findNode(name) {
  if (!name) return null
  return nodeMap.value.get(String(name))?.node ?? null
}

const selected = computed(() => findNode(selectedName.value))
const selectedLabel = computed(() => draftLabel.value.trim() || selected.value?.label || '')
const ready = computed(() => loaded.value && !loadError.value && Boolean(menuName.value))
const panelOpen = computed(() => Boolean(settingsOpen.value || selected.value))

// Levels below a node — 0 for a leaf, 1 for a parent of leaves.
function subtreeHeight(node) {
  if (!node.children.length) return 0
  return 1 + Math.max(...node.children.map(subtreeHeight))
}

// Depth a node sits at, counting a top-level entry as 1.
function depthOf(name) {
  return nodeMap.value.get(String(name))?.depth ?? 0
}

// Matches server depth validation so invalid drops are refused upfront.
function canNest(node, parentDepth) {
  return parentDepth + 1 + subtreeHeight(node) <= maxDepth.value
}

function canAddChild(node) {
  return depthOf(node.name) < maxDepth.value
}

function descendantNames(node) {
  const names = new Set([node.name])
  walk(node.children ?? [], (child) => names.add(child.name))
  return names
}

// Nodes from the top level down to `name`, or none when absent.
function pathTo(name, nodes = menu.value) {
  for (const node of nodes) {
    if (node.name === name) return [node]
    const below = pathTo(name, node.children)
    if (below.length) return [node, ...below]
  }
  return []
}

function validParentsFor(node) {
  const blocked = descendantNames(node)
  const targets = []
  if (node.parent && node.parent !== menuName.value && canNest(node, 0)) {
    targets.push({ name: '', label: __('Top level'), depth: 0 })
  }
  walk(menu.value, (candidate, depth) => {
    if (blocked.has(candidate.name) || candidate.name === node.parent) return
    if (!canNest(node, depth)) return
    const trail = pathTo(candidate.name).map((part) => part.label).join(' / ')
    targets.push({ name: candidate.name, label: trail || candidate.label, depth })
  })
  return targets
}

// Preserves expansion state across full-tree replacements from mutations.
function keepExpansion(nodes) {
  const known = new Set(nodeMap.value.keys())
  const open = new Set(expandedKeys.value)
  const next = []
  walk(nodes, (node, depth) => {
    if (known.has(node.name) ? open.has(node.name) : depth === 1) next.push(node.name)
  })
  expandedKeys.value = next
}

function apply(data) {
  if (!data?.menu) return

  keepExpansion(data.menu)
  menu.value = data.menu
  menuTitle.value = data.title
  menuType.value = data.menu_type
  menuLive.value = Boolean(data.live)
  if (data.max_depth) maxDepth.value = data.max_depth

  if (selectedName.value && !findNode(selectedName.value)) {
    selectedName.value = null
    inspectorDirty.value = false
  }
}

// Prompts before discarding unsaved inspector edits when switching context.
async function guardDirty() {
  if (!inspectorDirty.value || !selected.value) return true
  const ok = await confirmLeave(
    __('Discard changes to "{0}"?', [selected.value.label]),
    __('Your unsaved edits will be lost.'),
    __('Discard'),
  )
  if (ok) inspectorDirty.value = false
  return ok
}

function openAddDialog(parent = '') {
  addingUnder.value = parent
  addingOpen.value = true
}

function resetPanels() {
  selectedName.value = null
  settingsOpen.value = false
  inspectorDirty.value = false
}

// `revealUnder` expands the branch an entry was added to or moved into.
async function mutate(method, params = {}, revealUnder = '') {
  const targetMenu = menuName.value
  const before = new Set(nodeMap.value.keys())
  const data = await call(method, params)
  if (!data || menuName.value !== targetMenu) return null
  apply(data)
  const revealed = pathTo(revealUnder).map((node) => node.name)
  expandedKeys.value = [...new Set([...expandedKeys.value, ...revealed])]
  let addedName = null
  walk(menu.value, (node) => {
    if (!before.has(node.name)) addedName = node.name
  })
  return { ...data, addedName }
}

async function load(name = menuName.value) {
  const version = ++loadVersion
  const switching = name !== menuName.value
  if (switching) {
    menu.value = []
    menuTitle.value = ''
    menuType.value = ''
    menuLive.value = false
    expandedKeys.value = []
    resetPanels()
    menuName.value = name
  }
  if (switching || loadError.value) loaded.value = false
  loadError.value = null
  const { data, error } = await attempt('get_editor_data', { menu: name }, { quiet: true })
  if (version !== loadVersion) return
  loadError.value = error
  loaded.value = true
  apply(data)
}

export function useNavMenu() {
  return {
    menu,
    menuName,
    menuTitle,
    menuType,
    menuLive,
    settingsOpen,
    expandedKeys,
    maxDepth,
    loaded,
    ready,
    panelOpen,
    loadError,
    selectedName,
    selected,
    inspectorDirty,
    draftLabel,
    selectedLabel,
    addingUnder,
    addingOpen,
    savedTreeScrollTop,
    settingsSaveState,
    loading,
    load,
    call,
    mutate,
    findNode,
    pathTo,
    depthOf,
    canNest,
    canAddChild,
    validParentsFor,
    guardDirty,
    openAddDialog,
    resetPanels,
  }
}

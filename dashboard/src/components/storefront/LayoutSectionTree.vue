<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { Button, Dropdown, Tree } from 'frappe-ui'
import { blockLabel, canAddBlocks, isLastRequired, maxBlocks, pageLabel } from '../../data/themeLayout'
import { __ } from '../../data/translation'

const props = defineProps({
  editor: { type: Object, required: true },
})

const emit = defineEmits(['add-section'])

const {
  state,
  schemaByType,
  select,
  addBlock,
  duplicateSection,
  duplicateBlock,
  removeSection,
  removeBlock,
  toggleHidden,
  moveSection,
  moveBlock,
} = props.editor

const sectionKey = (group, sectionId) => `section:${group}:${sectionId}`
const blockKey = (group, sectionId, blockId) => `block:${group}:${sectionId}:${blockId}`
const partKey = (group) => `part:${group}`

function translated(value) {
  if (value && typeof value === 'object') return value[state.language] || value.en || ''
  return typeof value === 'string' ? value : ''
}

function detailOf(settings) {
  return translated(settings?.title) || translated(settings?.heading) || ''
}

function sectionNodes(part) {
  return part.layout.sections.map((section, index) => {
    const schema = schemaByType.value[section.type]
    const full = (section.blocks ?? []).length >= maxBlocks(schema)
    return {
      key: sectionKey(part.group, section.id),
      kind: 'section',
      group: part.group,
      sectionId: section.id,
      index,
      siblings: part.layout.sections.length,
      label: schema?.name ?? section.type,
      detail: detailOf(section.settings),
      hidden: Boolean(section.hidden),
      locked: isLastRequired(part.layout.sections, section, schema),
      canAddBlock: canAddBlocks(schema),
      full,
      blockTypes: Object.entries(schema?.blocks ?? {}),
      children: (section.blocks ?? []).map((block, blockIndex) => ({
        key: blockKey(part.group, section.id, block.id),
        kind: 'block',
        group: part.group,
        sectionId: section.id,
        blockId: block.id,
        index: blockIndex,
        siblings: section.blocks.length,
        hidden: Boolean(section.hidden),
        label: blockLabel(section, block, schema),
        detail: detailOf(block.settings),
        full,
      })),
    }
  })
}

// Touch has no hover to reveal a row's buttons, so there the menu is always shown and holds every action.
const isTouch = useMediaQuery('(pointer: coarse)')

const grouped = computed(() => state.parts.length > 1)

const emptyNode = (part) => ({ key: `empty:${part.group}`, kind: 'empty', group: part.group, label: __('No sections yet') })

const nodes = computed(() => {
  if (!grouped.value) return state.parts.flatMap(sectionNodes)
  return state.parts.map((part) => ({
    key: partKey(part.group),
    kind: 'part',
    group: part.group,
    label: pageLabel(part.group),
    children: part.layout.sections.length ? sectionNodes(part) : [emptyNode(part)],
  }))
})

const expandedKeys = ref([])

function expand(key) {
  if (!expandedKeys.value.includes(key)) expandedKeys.value = [...expandedKeys.value, key]
}

watch(
  () => state.parts.map((part) => part.group),
  (groups) => groups.forEach((group) => expand(partKey(group))),
  { immediate: true },
)

watch(
  () => state.selection,
  (selection) => {
    if (selection?.kind === 'block') expand(sectionKey(selection.group, selection.section))
    if (selection?.group) expand(partKey(selection.group))
    revealSelectedRow()
  },
  { immediate: true },
)

async function revealSelectedRow() {
  await nextTick()
  document.querySelector('[data-section-tree] [aria-current="true"]')?.scrollIntoView({ block: 'nearest' })
}

function isSelected(node) {
  const selection = state.selection
  if (selection?.kind !== node.kind || selection.group !== node.group) return false
  if (node.kind === 'section') return selection.section === node.sectionId
  return selection.section === node.sectionId && selection.block === node.blockId
}

function selectNode(node) {
  if (node.kind === 'section') select({ kind: 'section', group: node.group, section: node.sectionId })
  else select({ kind: 'block', group: node.group, section: node.sectionId, block: node.blockId })
}

const isEntry = (node) => node.kind === 'section' || node.kind === 'block'

// Tree toggles on Enter and Space. A section or block opens its settings instead; the arrow keys still expand it.
function selectFocusedRow(event) {
  const label = event.target.querySelector?.(':scope > [data-slot="row"] [data-tree-node]')
  if (event.target.role !== 'treeitem' || !label) return
  event.preventDefault()
  event.stopPropagation()
  label.click()
}

// The label starts after the chevron column. On a row without a chevron, that gap selects the row too.
function selectClickedRow(event) {
  const row = event.target.closest('[data-slot="row"]')
  if (!row || event.target.closest('button') || row.querySelector('[data-slot="toggle"]')) return
  row.querySelector('[data-tree-node]')?.click()
}

function blockFixedRowDrag(event) {
  if (!event.target.querySelector?.('[data-tree-node]')) event.preventDefault()
}

function canDrop({ node, target, position }) {
  if (position === 'inside' || !isEntry(node) || node.kind !== target.kind) return false
  if (node.group !== target.group) return false
  return node.kind === 'section' || node.sectionId === target.sectionId
}

function onDragEnd(info) {
  if (!info) return
  const { node } = info
  if (node.kind === 'section') moveSection(node.group, node.sectionId, info.newIndex)
  else if (node.kind === 'block') moveBlock(node.group, node.sectionId, node.blockId, info.newIndex)
}

function addBlockOptions(node) {
  return node.blockTypes.map(([type, blockSchema]) => ({
    label: blockSchema.name ?? type,
    icon: 'lucide-plus',
    disabled: node.full,
    onClick: () => {
      addBlock(node.group, node.sectionId, type)
      expand(node.key)
    },
  }))
}

function touchActions(node) {
  const add = addBlockOptions(node).map((option) => ({ ...option, label: __('Add {0}', [option.label]) }))
  if (node.locked) return add
  const toggle = {
    label: node.hidden ? __('Show') : __('Hide'),
    icon: node.hidden ? 'lucide-eye' : 'lucide-eye-off',
    onClick: () => toggleHidden(node.group, node.sectionId),
  }
  return [...add, toggle]
}

// Dragging needs a mouse, so touch moves a row from its menu.
function moveActions(node) {
  if (!isTouch.value) return []
  const isBlock = node.kind === 'block'
  const move = (index) =>
    isBlock
      ? moveBlock(node.group, node.sectionId, node.blockId, index)
      : moveSection(node.group, node.sectionId, index)
  return [
    ...(node.index > 0
      ? [{ label: __('Move up'), icon: 'lucide-arrow-up', onClick: () => move(node.index - 1) }]
      : []),
    ...(node.index < node.siblings - 1
      ? [{ label: __('Move down'), icon: 'lucide-arrow-down', onClick: () => move(node.index + 1) }]
      : []),
  ]
}

function rowActions(node) {
  if (node.kind === 'block') {
    return [
      ...moveActions(node),
      {
        label: __('Duplicate'),
        icon: 'lucide-copy',
        disabled: node.full,
        onClick: () => duplicateBlock(node.group, node.sectionId, node.blockId),
      },
      {
        label: __('Remove'),
        icon: 'lucide-trash-2',
        theme: 'red',
        onClick: () => removeBlock(node.group, node.sectionId, node.blockId),
      },
    ]
  }
  return [
    ...(isTouch.value ? touchActions(node) : []),
    ...moveActions(node),
    { label: __('Duplicate'), icon: 'lucide-copy', onClick: () => duplicateSection(node.group, node.sectionId) },
    ...(node.locked
      ? []
      : [
          {
            label: __('Remove'),
            icon: 'lucide-trash-2',
            theme: 'red',
            onClick: () => removeSection(node.group, node.sectionId),
          },
        ]),
  ]
}
</script>

<template>
  <div class="section-tree flex flex-col gap-1" data-section-tree>
    <div v-if="!grouped" class="flex items-center justify-between px-2">
      <p class="text-sm text-ink-gray-5">{{ __('Sections') }}</p>
      <Button
        variant="ghost"
        icon-left="lucide-plus"
        :label="__('Add section')"
        @click="emit('add-section', editor.pagePart.value?.group)"
      />
    </div>

    <Tree
      v-model:expanded="expandedKeys"
      :nodes="nodes"
      node-key="key"
      draggable
      guides="none"
      :move="canDrop"
      @click="selectClickedRow"
      @dragstart.capture="blockFixedRowDrag"
      @keydown.enter.capture="selectFocusedRow"
      @keydown.space.capture="selectFocusedRow"
      @drag-end="onDragEnd"
    >
      <template #item-label="{ node }">
        <span v-if="node.kind === 'part'" class="min-w-0 flex-1 truncate text-sm font-medium text-ink-gray-6">
          {{ node.label }}
        </span>
        <span v-else-if="node.kind === 'empty'" class="min-w-0 flex-1 truncate text-base text-ink-gray-5" data-empty-row>
          {{ node.label }}
        </span>
        <button
          v-else
          type="button"
          tabindex="-1"
          class="flex min-w-0 flex-1 items-center gap-1 self-stretch text-start text-base"
          :class="[isSelected(node) ? 'font-medium' : '', node.hidden ? 'text-ink-gray-6' : 'text-ink-gray-8']"
          :aria-current="isSelected(node) ? 'true' : undefined"
          :data-tree-node="node.key"
          :title="node.detail ? `${node.label} · ${node.detail}` : undefined"
          @click.stop="selectNode(node)"
          @keydown.enter.stop
          @keydown.space.stop
        >
          <span class="max-w-full shrink-0 truncate">{{ node.label }}</span>
          <span v-if="node.detail" class="min-w-0 truncate font-normal" :class="isSelected(node) ? 'text-ink-gray-7' : 'text-ink-gray-6'">· {{ node.detail }}</span>
        </button>
      </template>

      <template #item-suffix="{ node }">
        <div v-if="node.kind === 'part'" class="flex shrink-0 items-center" @click.stop @keydown.stop>
          <Button
            variant="ghost"
            class="row-action"
            :aria-label="__('Add section to {0}', [node.label])"
            :data-add-section="node.group"
            @click="emit('add-section', node.group)"
          >
            <template #icon>
              <span class="lucide-plus size-4 text-ink-gray-5" aria-hidden="true" />
            </template>
          </Button>
        </div>
        <Button
          v-else-if="node.kind === 'empty'"
          variant="ghost"
          icon-left="lucide-plus"
          :label="__('Add section')"
          @click.stop="emit('add-section', node.group)"
          @keydown.stop
        />
        <span
          v-else-if="node.kind === 'section' && node.hidden && !isTouch && !isSelected(node)"
          class="hidden-mark grid size-6 shrink-0 place-items-center group-has-[:focus-visible]/row:hidden group-hover/row:hidden group-has-[[data-state=open]]/row:hidden"
          aria-hidden="true"
        >
          <span class="lucide-eye-off size-4 text-ink-gray-4" />
        </span>
        <div
          v-if="isEntry(node)"
          class="row-actions shrink-0 items-center has-[:focus-visible]:flex group-hover/row:flex has-[[data-state=open]]:flex"
          :class="isSelected(node) || isTouch ? 'flex' : 'hidden'"
          @click.stop
          @keydown.stop
        >
          <Button
            v-if="isTouch && node.hidden && node.kind === 'section'"
            variant="ghost"
            class="row-action"
            :aria-label="__('Show {0}', [node.label])"
            @click="toggleHidden(node.group, node.sectionId)"
          >
            <template #icon>
              <span class="lucide-eye-off size-4 text-ink-gray-5" aria-hidden="true" />
            </template>
          </Button>
          <Dropdown v-if="node.canAddBlock && !isTouch" :options="addBlockOptions(node)" align="end">
            <Button variant="ghost" class="row-action" :aria-label="__('Add block to {0}', [node.label])">
              <template #icon>
                <span class="lucide-plus size-4 text-ink-gray-5" aria-hidden="true" />
              </template>
            </Button>
          </Dropdown>
          <Dropdown :options="rowActions(node)" align="end">
            <Button variant="ghost" class="row-action" :aria-label="__('{0} actions', [node.label])">
              <template #icon>
                <span class="lucide-ellipsis size-4 text-ink-gray-5" aria-hidden="true" />
              </template>
            </Button>
          </Dropdown>
          <Button
            v-if="node.kind === 'section' && !node.locked && !isTouch"
            variant="ghost"
            class="row-action"
            :aria-label="node.hidden ? __('Show {0}', [node.label]) : __('Hide {0}', [node.label])"
            @click="toggleHidden(node.group, node.sectionId)"
          >
            <template #icon>
              <span
                class="size-4 text-ink-gray-5"
                :class="node.hidden ? 'lucide-eye-off' : 'lucide-eye'"
                aria-hidden="true"
              />
            </template>
          </Button>
        </div>
      </template>
    </Tree>
  </div>
</template>

<style scoped>
/* Two columns for every row: a 20px chevron column (centre 16px), then the label (32px). Only blocks step in. */
.section-tree {
  --tree-indent: 0px;
  --block-guide: 16px;
}
.section-tree :deep(.frappe-tree > li + li) {
  margin-top: 12px;
}
.section-tree :deep([role='treeitem']:has(> [data-slot='row'] [data-tree-node^='section:']) > [role='group']) {
  margin-inline-start: var(--block-guide);
  border-inline-start: 1px solid var(--outline-gray-2);
  padding-inline-start: 7px;
}
.section-tree :deep([data-slot='row']:has([data-tree-node^='block:']) > span:first-child) {
  width: 12px;
}
.section-tree :deep([data-slot='row']:not(:has([data-tree-node]))) {
  cursor: default;
}
.section-tree :deep([data-slot='row']:has([data-state='open'])) {
  background: var(--surface-gray-2);
}
.section-tree :deep([data-slot='row']:has([aria-current='true'])) {
  background: var(--surface-gray-3);
}
.section-tree :deep([data-slot='row']:has([data-empty-row])) {
  background: transparent;
}
/* The arrow keys focus the row, not a button in it: show its buttons so Tab can reach them. */
.section-tree :deep([role='treeitem']:focus-visible > [data-slot='row'] .row-actions) {
  display: flex;
}
.section-tree :deep([role='treeitem']:focus-visible > [data-slot='row'] .hidden-mark) {
  display: none;
}
.row-action {
  width: 24px;
  height: 24px;
}
@media (pointer: coarse) {
  .section-tree {
    --tree-row-height: 44px;
  }
  .section-tree :deep([data-slot='toggle'])::after {
    content: '';
    position: absolute;
    inset-block: 0;
    inset-inline-start: 0;
    width: 32px;
  }
  .row-action {
    width: 40px;
    height: 40px;
  }
}
</style>

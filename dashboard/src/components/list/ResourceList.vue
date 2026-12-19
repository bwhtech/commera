<script setup>
/** The one Commera list shell: toolbar, filters, bulk bar, table, pagination, empty and error states, driven by useResourceList. */
import { computed, ref, useSlots } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Button, ScrollArea, Tooltip } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListHeaderCellSort, ListRow, ListRows } from 'frappe-ui/list'
import { Filter } from '@framework/ui/Filter'
import BulkBar from '../BulkBar.vue'
import EmptyState from '../EmptyState.vue'
import ListPagination from '../ListPagination.vue'
import ListSkeleton from '../ListSkeleton.vue'
import ListTabs from '../ListTabs.vue'
import ResponsiveButton from '../ResponsiveButton.vue'
import SearchInput from '../SearchInput.vue'
import FilterChips from './FilterChips.vue'
import ListSortButton from './ListSortButton.vue'
import ListToolbar from './ListToolbar.vue'
import { buildGridColumns, columnClass, skeletonColumnCount, visibleColumns } from './columns'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { ia } from '../../ia/store'
import { useIsMobile } from '../../utils/useIsMobile'
import { useListKeyboard } from '../../utils/useListKeyboard'
import { usePageQuery } from '../../utils/pageWidth'

const props = defineProps({
  // The return value of useResourceList.
  list: { type: Object, required: true },
  // [{ key, label, width, hideBelow, align, sortKey, tooltip, headerClass, cellClass, hidden }]
  columns: { type: Array, required: true },
  gridColumns: { type: [Array, Object], default: null },
  rowKey: { type: String, default: 'name' },
  rowRoute: { type: Function, default: null },
  // A number, or { mobile, desktop }; a missing mobile height lets phone rows grow with their content.
  rowHeight: { type: [Number, Object], default: undefined },
  rowClass: { type: [String, Function], default: '' },
  listClass: { type: String, default: '' },
  searchable: { type: Boolean, default: true },
  searchPlaceholder: { type: String, default: '' },
  filterDoctype: { type: String, default: '' },
  sortChoices: { type: Array, default: () => [] },
  selectable: { type: Boolean, default: false },
  bulkSelectedLabel: { type: Function, default: null },
  bulkEmptyLabel: { type: String, default: '' },
  bulkBusy: { type: Boolean, default: false },
  paginate: { type: Boolean, default: true },
  // { rows, thumb, lines, rowClass }, passed to ListSkeleton.
  skeleton: { type: Object, default: () => ({}) },
  emptyIcon: { type: String, default: 'lucide-inbox' },
  emptyTitle: { type: String, default: '' },
  emptyDescription: { type: String, default: '' },
  emptyFilteredIcon: { type: String, default: '' },
  searchAllLabel: { type: String, default: '' },
  errorTitle: { type: String, default: '' },
  refreshErrorTitle: { type: String, default: '' },
  hideHeaderOnMobile: { type: Boolean, default: false },
  hideToolbarWhenEmpty: { type: Boolean, default: false },
  keyboardNav: { type: Boolean, default: true },
})

const slots = useSlots()
const router = useRouter()
const isMobile = useIsMobile()
const isSm = usePageQuery('(min-width: 640px)')
const isMd = usePageQuery('(min-width: 768px)')
const isLg = usePageQuery('(min-width: 1024px)')
const isXl = usePageQuery('(min-width: 1280px)')

const shownColumns = computed(() => visibleColumns(props.columns))
const listColumns = computed(() => props.gridColumns ?? buildGridColumns(props.columns))
const breakpoint = computed(() => {
  if (isXl.value) return 'xl'
  if (isLg.value) return 'lg'
  if (isMd.value) return 'md'
  return isSm.value ? 'sm' : 'base'
})
const skeletonColumns = computed(() => skeletonColumnCount(props.columns, props.gridColumns, breakpoint.value))

const defaultRowHeight = computed(() => Math.max(ia.density, 44))
const resolvedRowHeight = computed(() => {
  const height = props.rowHeight
  if (height === null) return undefined
  if (typeof height === 'number') return height
  if (height && typeof height === 'object') return isMobile.value ? height.mobile : (height.desktop ?? defaultRowHeight.value)
  return defaultRowHeight.value
})

const resolvedRowClass = (item) => (typeof props.rowClass === 'function' ? props.rowClass(item) : props.rowClass)
const headerAlign = (column) => (column.align === 'end' ? 'end' : undefined)

const selecting = computed(() => props.selectable && props.list.selecting.value)
const hasRows = computed(() => props.list.rows.value.length > 0)
const showFilters = computed(() => Boolean(props.filterDoctype) && props.list.hasFilters.value)
const showSort = computed(() => props.sortChoices.length > 0 && Boolean(props.list.sort.value))
const showToolbar = computed(() => {
  if (!props.hideToolbarWhenEmpty) return true
  const { isEmpty, empty, error } = props.list
  if (error.value && !hasRows.value) return false
  return !(isEmpty.value && !empty.value.isFiltered)
})
const canRetry = computed(() => props.list.error.value?.type !== 'PermissionError')
const errorText = computed(() => errorMessage(props.list.error.value))
const showSearchAll = computed(() => Boolean(props.searchAllLabel) && props.list.empty.value.showSearchAll)
const showEmptyActions = computed(
  () => showSearchAll.value || (!props.list.empty.value.isFiltered && Boolean(slots['empty-actions'])),
)
const selectedLabel = computed(() => {
  const count = props.list.selection.value.length
  return props.bulkSelectedLabel ? props.bulkSelectedLabel(count) : __('{0} selected', [count])
})

function toggleSelecting() {
  if (props.list.selecting.value) props.list.endSelecting()
  else props.list.selecting.value = true
}

function searchAll() {
  props.list.tab.value = props.list.defaultTab
}

const container = ref(null)
const keyboard = useListKeyboard({
  container,
  rows: () => props.list.rows.value,
  rowKey: props.rowKey,
  enabled: () => props.keyboardNav && Boolean(props.rowRoute) && !selecting.value && !isMobile.value,
  onOpen: (item, { newTab }) => {
    const target = props.rowRoute(item)
    if (!target) return
    if (newTab) window.open(router.resolve(target).href, '_blank', 'noopener')
    else router.push(target)
  },
})
const isKeyboardRow = (item) => keyboard.activeKey.value === String(item[props.rowKey]) || undefined
</script>

<template>
  <div ref="container">
    <slot name="banner" />

    <ListToolbar v-if="showToolbar">
      <template v-if="list.hasTabs.value" #tabs>
        <ListTabs v-model="list.tab.value" :options="list.tabs.value" />
      </template>
      <template v-if="searchable" #search>
        <SearchInput v-model="list.query.value" class="w-full" :placeholder="searchPlaceholder || __('Search')" />
      </template>
      <!-- max-w-full keeps Filter's trigger, and the popover anchored to it, inside a phone's width. -->
      <div v-if="showFilters" class="max-w-full">
        <Filter v-model="list.conditions.value" :doctype="filterDoctype" :fields="list.availableFilters.value" />
      </div>
      <ListSortButton v-if="showSort" v-model="list.sort.value" :choices="sortChoices" />
      <ResponsiveButton
        v-if="selectable"
        :label="list.selecting.value ? __('Cancel selection') : __('Select')"
        icon="lucide-list-checks"
        :variant="list.selecting.value ? 'solid' : 'subtle'"
        theme="gray"
        @click="toggleSelecting"
      />
      <slot name="toolbar-actions" />
    </ListToolbar>

    <slot name="subtoolbar" />
    <FilterChips v-if="showFilters" v-model="list.conditions.value" :fields="list.availableFilters.value" :clearable="hasRows" />

    <BulkBar
      v-if="selecting"
      :count="list.selection.value.length"
      :selected-label="selectedLabel"
      :empty-label="bulkEmptyLabel || __('Select items to act on them')"
      :busy="bulkBusy"
      @done="list.endSelecting()"
    >
      <template v-if="$slots['bulk-actions']" #default="{ count }">
        <slot name="bulk-actions" :count="count" :selection="list.selection.value" />
      </template>
    </BulkBar>

    <slot name="before-list" />

    <!-- A failed refresh keeps the rows already loaded on screen and says so above them. -->
    <Alert
      v-if="list.error.value && hasRows"
      class="mt-3"
      theme="red"
      :title="refreshErrorTitle || __('Could not refresh this list')"
      :description="errorText"
    >
      <template v-if="canRetry" #actions>
        <Button :label="__('Try again')" variant="subtle" theme="gray" @click="list.reload()" />
      </template>
    </Alert>

    <EmptyState
      v-if="list.error.value && !hasRows"
      icon="lucide-triangle-alert"
      :title="errorTitle || __('Could not load this list')"
      :description="errorText"
    >
      <template v-if="canRetry" #actions>
        <Button :label="__('Try again')" variant="subtle" theme="gray" @click="list.reload()" />
      </template>
    </EmptyState>

    <!-- An empty result keeps no header row floating above the empty state. -->
    <ScrollArea
      v-else-if="list.isInitialLoading.value || hasRows"
      v-scroll-fade
      orientation="horizontal"
      class="mt-3"
      :aria-busy="list.request.loading || undefined"
    >
      <List
        v-model:selection="list.selection.value"
        :columns="listColumns"
        :row-height="resolvedRowHeight"
        :selectable="selecting"
        :class="listClass"
      >
        <!-- gray-6: frappe-ui's gray-5 header is 4.18:1, under AA for 13px text. -->
        <ListHeader class="text-ink-gray-6" :class="{ 'max-sm:hidden': hideHeaderOnMobile }">
          <template v-for="column in shownColumns" :key="column.key">
            <ListHeaderCellSort
              v-if="column.sortKey"
              :class="[columnClass(column), column.headerClass]"
              :align="headerAlign(column)"
              :direction="list.directionFor(column.sortKey)"
              @click="list.toggleSort(column.sortKey)"
            >
              <slot :name="`header-${column.key}`" :column="column">
                <Tooltip v-if="column.tooltip" :text="column.tooltip">
                  <span>{{ column.label }}</span>
                </Tooltip>
                <template v-else>{{ column.label }}</template>
              </slot>
            </ListHeaderCellSort>
            <ListHeaderCell
              v-else
              :class="[columnClass(column), column.headerClass, { 'justify-end': column.align === 'end' }]"
            >
              <slot :name="`header-${column.key}`" :column="column">
                <Tooltip v-if="column.tooltip" :text="column.tooltip">
                  <span>{{ column.label }}</span>
                </Tooltip>
                <template v-else>{{ column.label }}</template>
              </slot>
            </ListHeaderCell>
          </template>
        </ListHeader>

        <ListSkeleton
          v-if="list.isInitialLoading.value"
          :columns="skeletonColumns"
          :rows="skeleton.rows"
          :thumb="skeleton.thumb"
          :lines="skeleton.lines"
          :row-class="skeleton.rowClass"
        />
        <!-- A refresh dims the rows in place rather than swapping them for a skeleton. -->
        <div
          v-else
          class="transition-opacity duration-150 motion-reduce:transition-none"
          :class="{ 'opacity-60': list.isRefreshing.value }"
        >
          <ListRows :items="list.rows.value" :row-key="rowKey">
            <template #default="{ item, index, value, selected, active }">
              <slot
                v-if="$slots.row"
                name="row"
                :item="item"
                :index="index"
                :value="value"
                :selected="selected"
                :active="active"
                :keyboard-row="isKeyboardRow(item)"
              />
              <ListRow
                v-else
                :route="rowRoute?.(item)"
                :value="item[rowKey]"
                :class="resolvedRowClass(item)"
                :data-keyboard-row="isKeyboardRow(item)"
              >
                <ListCell
                  v-for="column in shownColumns"
                  :key="column.key"
                  :class="[columnClass(column), column.cellClass, { 'justify-end text-end': column.align === 'end' }]"
                >
                  <slot :name="`cell-${column.key}`" :item="item" :column="column" :index="index">
                    <span class="truncate text-base text-ink-gray-7">{{ item[column.key] ?? '—' }}</span>
                  </slot>
                </ListCell>
              </ListRow>
            </template>
          </ListRows>
        </div>
      </List>
    </ScrollArea>

    <ListPagination
      v-if="paginate && list.total.value"
      v-model:page="list.page.value"
      v-model:page-size="list.pageSize.value"
      :total="list.total.value"
    />

    <EmptyState
      v-if="list.isEmpty.value"
      :icon="emptyIcon"
      :title="emptyTitle"
      :description="emptyDescription"
      :filtered="list.empty.value.isFiltered"
      :filtered-icon="emptyFilteredIcon || (list.empty.value.isSearched ? 'lucide-search-x' : emptyIcon)"
      :filtered-title="list.empty.value.title"
      :filtered-description="list.empty.value.description"
      :clearable="list.empty.value.clearable"
      :clear-label="list.empty.value.clearLabel"
      :clear-quiet="list.empty.value.clearQuiet"
      @clear="list.clearFilters()"
    >
      <template v-if="showEmptyActions" #actions>
        <Button v-if="showSearchAll" :label="searchAllLabel" variant="subtle" theme="gray" @click="searchAll" />
        <slot v-if="!list.empty.value.isFiltered" name="empty-actions" />
      </template>
    </EmptyState>

    <!-- Room under the last row, so the floating bulk bar never covers it or the pagination. -->
    <div v-if="selecting" class="h-36 sm:h-20" aria-hidden="true" />
  </div>
</template>

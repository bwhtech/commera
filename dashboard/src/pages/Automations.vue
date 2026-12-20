<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button, Dropdown, Switch, Tooltip, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import AutomationRunsDialog from '../components/automations/AutomationRunsDialog.vue'
import AutomationTemplateDialog from '../components/automations/AutomationTemplateDialog.vue'
import {
  DOCTYPE_FILTER_OPTIONS,
  TRIGGER_FILTER_OPTIONS,
  TRIGGER_LABELS,
  automationActions,
  automationMetaLine,
  runCountLabel,
  runStatusLabel,
  runStatusTheme,
} from '../data/automations'
import { shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useResourceList } from '../data/useResourceList'
import { ia } from '../ia/store'
import { askConfirm } from '../utils/confirmDialog'
import { useCreateQuery } from '../utils/useCreateQuery'

const router = useRouter()

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Enabled'), value: 'enabled', counted: true },
  { label: __('Disabled'), value: 'disabled', counted: true },
  { label: __('Paused'), value: 'paused', counted: true },
]

const SORT_CHOICES = [
  { key: 'modified', direction: 'desc', label: __('Recently updated') },
  { key: 'created', direction: 'desc', label: __('Newest') },
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
]

// Filter shows translated trigger labels; server matches the stored English values.
const TRIGGER_LABEL_TO_VALUE = Object.fromEntries(
  TRIGGER_FILTER_OPTIONS.map((value) => [TRIGGER_LABELS[value] ?? value, value]),
)

const FILTER_FIELDS = [
  {
    fieldname: 'document_type',
    label: __('Document'),
    fieldtype: 'Select',
    options: DOCTYPE_FILTER_OPTIONS.join('\n'),
  },
  {
    fieldname: 'trigger_type',
    label: __('Trigger'),
    fieldtype: 'Select',
    options: TRIGGER_FILTER_OPTIONS.map((value) => TRIGGER_LABELS[value] ?? value).join('\n'),
  },
]

function toServerConditions(filters) {
  return filters.map(([fieldname, operator, value]) => {
    if (fieldname !== 'trigger_type' || operator === 'is') return [fieldname, operator, value]
    const toValue = (label) => TRIGGER_LABEL_TO_VALUE[label] ?? label
    return [fieldname, operator, Array.isArray(value) ? value.map(toValue) : toValue(value)]
  })
}

const columns = [
  {
    key: 'automation',
    label: __('Automation'),
    width: { base: 'minmax(0,1fr)', sm: 'minmax(16rem,1fr)' },
    sortKey: 'title',
  },
  { key: 'runs', label: __('Runs'), width: '11rem', hideBelow: 'sm' },
  { key: 'updated', label: __('Updated'), width: '7.5rem', hideBelow: 'lg', align: 'end', sortKey: 'modified' },
  { key: 'enabled', label: __('Enabled'), width: '5.5rem', align: 'end' },
  { key: 'actions', label: '', width: '2.5rem', align: 'end' },
]

const list = useResourceList({
  endpoint: 'automations.get_automations',
  rowsKey: 'automations',
  rowKey: 'name',
  tabs: TABS,
  emptyMessages: { filters: __('No automations match') },
  defaultSort: { key: 'modified', direction: 'desc' },
  ascSortKeys: ['title'],
  filterFields: FILTER_FIELDS,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(toServerConditions(filters)) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const toggling = reactive({})
const creating = ref(false)
const runsTarget = ref(null)
const runsOpen = ref(false)

useCreateQuery(() => (creating.value = true))

const automationRoute = (item) => ({ name: 'AutomationEditor', params: { id: item.name } })

function createAutomation() {
  creating.value = true
}

function openRuns(item) {
  runsTarget.value = item
  runsOpen.value = true
}

async function toggleEnabled(item, nextEnabled) {
  if (toggling[item.name]) return
  toggling[item.name] = true
  const updated = await automationActions.call('set_automation_enabled', {
    name: item.name,
    enabled: nextEnabled ? 1 : 0,
  })
  toggling[item.name] = false
  if (!updated) return
  toast.success(nextEnabled ? __('"{0}" enabled', [item.title]) : __('"{0}" disabled', [item.title]))
  list.reload()
}

async function deleteAutomation(item) {
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [item.title]),
    message: item.is_abandoned_checkout_default
      ? __('This removes the abandoned checkout recovery workflow. You can recreate it anytime by turning recovery back on in Checkout settings.')
      : __('This workflow and its steps will be permanently removed.'),
    confirmLabel: __('Delete automation'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed) return
  const deleted = await automationActions.call('delete_automation', { name: item.name })
  if (!deleted) return
  toast.success(__('"{0}" deleted', [item.title]))
  list.reload()
}

function rowActions(item) {
  const actions = [
    {
      label: __('Edit in builder'),
      icon: 'lucide-workflow',
      onClick: () => router.push(automationRoute(item)),
    },
    {
      label: __('View runs'),
      icon: 'lucide-history',
      onClick: () => openRuns(item),
    },
  ]
  if (!item.run_count) {
    actions.push({
      label: __('Delete'),
      icon: 'lucide-trash-2',
      theme: 'red',
      onClick: () => deleteAutomation(item),
    })
  }
  return actions
}
</script>

<template>
  <AppPageHeader :title="__('Automations')">
    <template #actions>
      <Button
        :label="__('New automation')"
        variant="solid"
        theme="gray"
        icon-left="lucide-plus"
        @click="createAutomation"
      />
    </template>
  </AppPageHeader>

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="automationRoute"
      :row-height="Math.max(ia.density, 56)"
      list-class="sm:min-w-[44rem] lg:min-w-[52rem]"
      :search-placeholder="__('Search automations')"
      filter-doctype="Automation Flow"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-workflow"
      :empty-title="__('No automations yet')"
      :empty-description="__('Build visual workflows that react to abandoned checkouts, orders, reviews, and other store events.')"
    >
      <template #header-actions>
        <span class="sr-only">{{ __('Actions') }}</span>
      </template>

      <template #row="{ item, keyboardRow }">
        <!-- Stretched link opens the builder; interactive cells sit at z-10 so clicks stay local. -->
        <ListRow
          :value="item.name"
          class="relative cursor-pointer transition-colors duration-150 active:bg-surface-gray-2 sm:rounded-5 sm:hover:bg-surface-gray-1"
          :data-keyboard-row="keyboardRow"
        >
          <ListCell>
            <RouterLink
              :to="automationRoute(item)"
              class="block min-w-0 focus-visible:outline-none after:absolute after:inset-0 after:z-0 focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink-gray-8 sm:after:rounded-5"
              :title="item.title"
            >
              <span class="flex min-w-0 items-center gap-2">
                <span class="truncate text-base-medium text-ink-gray-8" dir="auto">
                  {{ item.title }}
                </span>
                <Tooltip v-if="item.disabled_reason" :text="item.disabled_reason">
                  <Badge
                    class="relative z-10 shrink-0"
                    :label="__('Paused')"
                    theme="amber"
                    variant="subtle"
                    size="sm"
                  />
                </Tooltip>
              </span>
              <span class="mt-0.5 block truncate text-sm text-ink-gray-6">
                {{ automationMetaLine(item) }}
              </span>
            </RouterLink>
          </ListCell>

          <ListCell class="relative z-10 max-sm:hidden">
            <button
              type="button"
              class="inline-flex max-w-full items-center gap-2 rounded-4 px-1.5 py-1 text-start transition-colors hover:bg-surface-gray-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-ink-gray-8"
              @click="openRuns(item)"
            >
              <Badge
                v-if="item.run_count && item.last_run_status"
                :label="runStatusLabel(item.last_run_status)"
                :theme="runStatusTheme(item.last_run_status)"
                variant="subtle"
                size="sm"
              />
              <span
                class="truncate text-sm tabular-nums"
                :class="item.run_count ? 'text-ink-gray-7' : 'text-ink-gray-5'"
              >
                {{ runCountLabel(item.run_count) }}
              </span>
            </button>
          </ListCell>

          <ListCell class="max-lg:hidden justify-end text-end">
            <span class="text-sm tabular-nums text-ink-gray-6">{{ shortDate(item.modified) }}</span>
          </ListCell>

          <ListCell class="relative z-10 justify-end">
            <Switch
              size="sm"
              :model-value="Boolean(item.enabled)"
              :disabled="Boolean(toggling[item.name])"
              :aria-label="__('Enable {0}', [item.title])"
              @update:model-value="toggleEnabled(item, $event)"
            />
          </ListCell>

          <ListCell class="relative z-10 justify-end">
            <Dropdown :options="rowActions(item)" align="end">
              <Button
                icon="lucide-ellipsis"
                variant="ghost"
                :aria-label="__('More actions for {0}', [item.title])"
              />
            </Dropdown>
          </ListCell>
        </ListRow>
      </template>

      <template #empty-actions>
        <Button variant="subtle" theme="gray" :label="__('New automation')" @click="createAutomation" />
      </template>
    </ResourceList>
  </PageBody>

  <AutomationTemplateDialog v-model:open="creating" />

  <AutomationRunsDialog
    v-if="runsTarget"
    :key="runsTarget.name"
    v-model:open="runsOpen"
    :automation="runsTarget"
  />
</template>

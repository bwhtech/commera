<script setup>
import { computed, ref, watch } from 'vue'
import { Combobox } from 'frappe-ui'
import NewCategoryDialog from './NewCategoryDialog.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { useLinkSearch } from '../data/linkSearch'
import { sameName } from '../data/product'
import { __ } from '../data/translation'

defineOptions({ inheritAttrs: false })

const props = defineProps({
  placeholder: { type: String, default: () => __('Search categories') },
  suggestions: { type: Array, default: () => [] },
})

const category = defineModel({ type: String, default: '' })
const selection = defineModel('selection', { type: Object, default: null })
const open = defineModel('open', { type: Boolean, default: false })

const parent = ref('')
const search = useLinkSearch('catalog.get_category_choices', () => ({ parent: parent.value }))
const query = computed(() => search.query.value.trim())
const level = computed(() => (query.value ? null : search.results.data?.category))
const choices = computed(() => search.results.data?.choices ?? [])

const lookedUp = ref('')
const lookup = useAdminRead('catalog.get_category_choices', {
  immediate: false,
  params: () => ({ parent: lookedUp.value }),
})

async function getParentValue(value) {
  if (selection.value?.value === value && selection.value.parent_value !== undefined) return selection.value.parent_value
  lookedUp.value = value
  await lookup.reload()
  return lookup.data?.category?.parent_value ?? ''
}

watch(search.open, async (isOpen) => {
  open.value = isOpen
  if (!isOpen) return
  search.query.value = ''
  parent.value = category.value ? await getParentValue(category.value) : ''
})

watch(
  category,
  async (value) => {
    if (!value) {
      selection.value = null
      return
    }
    if (selection.value?.value === value) return
    lookedUp.value = value
    await lookup.reload()
    if (category.value !== value) return
    selection.value = lookup.data?.category ?? { value, name: value, parent: '' }
  },
  { immediate: true },
)

function pick(choice) {
  selection.value = { value: choice.value, name: choice.name, parent: choice.parent, parent_value: choice.parent_value }
  category.value = choice.value
}

const createAction = useAdminAction('catalog.create_category')
const taxOptions = useAdminRead('taxes.get_product_tax_options', { immediate: false, quiet: true })
const newCategoryOpen = ref(false)
const newCategoryTitle = ref('')

function pickCreated(name) {
  pick({ value: name, name, parent: '' })
}

async function createCategory(title) {
  if (!taxOptions.data) await taxOptions.reload()
  if (taxOptions.data?.show_hsn) {
    newCategoryTitle.value = title
    newCategoryOpen.value = true
    return
  }
  if (await trySubmit(createAction, { title, top_level: 1 })) pickCreated(createAction.data.name)
}

function getRow(choice) {
  const row = {
    type: 'custom',
    key: `row-${choice.value}`,
    label: choice.name,
    value: choice.value,
    parent: query.value ? choice.parent : '',
  }
  if (query.value || !choice.has_children) return { ...row, onClick: () => pick(choice) }
  return { ...row, opens: true, keepOpen: true, onClick: () => (parent.value = choice.value) }
}

const getSuggestionRow = (choice) => ({
  type: 'custom',
  key: `suggested-${choice.value}`,
  label: choice.name,
  value: `suggested-${choice.value}`,
  parent: choice.parent,
  onClick: () => pick(choice),
})

const options = computed(() => {
  const rows = choices.value.map(getRow)
  if (level.value) {
    rows.unshift(
      {
        type: 'custom',
        key: 'back',
        label: __('Back to {0}', [level.value.parent || __('all categories')]),
        icon: 'lucide-arrow-left',
        keepOpen: true,
        onClick: () => (parent.value = level.value.parent_value),
      },
      {
        type: 'custom',
        key: 'level',
        label: level.value.name,
        value: level.value.value,
        heading: true,
        onClick: () => pick(level.value),
      },
    )
  }
  if (query.value && !choices.value.some((choice) => sameName(choice.name, query.value))) {
    rows.push({
      type: 'custom',
      key: 'create',
      label: __('Create “{0}”', [query.value]),
      icon: 'lucide-plus',
      onClick: () => createCategory(query.value),
    })
  }
  if (query.value || level.value || category.value || !props.suggestions.length) return rows
  return [
    { group: __('Suggested'), options: props.suggestions.map(getSuggestionRow) },
    { group: __('All categories'), options: rows },
  ]
})

function pickValue(value) {
  if (value === selection.value?.value) return
  const choice = choices.value.find((row) => row.value === value)
  if (choice) pick(choice)
}
</script>

<template>
  <Combobox
    v-bind="$attrs"
    v-model:open="search.open.value"
    v-model:query="search.query.value"
    :model-value="category || null"
    :options="options"
    :placeholder="placeholder"
    :filterable="false"
    :loading="search.results.loading && !search.results.data"
    :empty-text="__('No categories here')"
    @update:model-value="pickValue"
  >
    <template #trigger="{ open: isOpen, disabled }">
      <button
        type="button"
        :disabled="disabled"
        :data-state="isOpen ? 'open' : 'closed'"
        class="relative flex min-h-7 w-full items-center gap-2 rounded-4 border border-transparent bg-surface-gray-2 py-1 ps-1 pe-2 text-start text-base text-ink-gray-7 transition-[background-color,border-color,box-shadow] duration-150 hover:border-outline-elevation-2 hover:bg-surface-gray-3 data-[state=open]:focus-ring"
      >
        <span class="flex min-w-0 flex-1 items-center">
          <span v-if="selection" class="min-w-0 break-words px-1 py-0.5 leading-snug text-ink-gray-8" dir="auto">
            {{ selection.name }}
            <span v-if="selection.parent" class="text-ink-gray-5">{{ __('in {0}', [selection.parent]) }}</span>
          </span>
          <span v-else class="min-w-0 truncate px-1 text-ink-gray-4">
            {{ suggestions.length ? __('Suggested: {0}', [suggestions[0].name]) : __('Pick a category') }}
          </span>
        </span>
        <span
          :class="['lucide-chevron-down size-4 shrink-0 text-ink-gray-4 transition-transform', isOpen && 'rotate-180']"
        />
      </button>
    </template>
    <template #item-prefix="{ item }">
      <span v-if="item.icon" :class="[item.icon, 'size-4 shrink-0 text-ink-gray-6 rtl:-scale-x-100']" />
      <span v-else class="flex size-4 shrink-0 items-center justify-center">
        <span v-if="item.value && item.value === category" class="lucide-check size-4 text-ink-gray-8" />
      </span>
    </template>
    <template #item-label="{ item }">
      <div :class="['w-44 truncate leading-tighter sm:w-60', item.heading && 'font-medium text-ink-gray-9']">
        {{ item.label }}
      </div>
    </template>
    <template #item-suffix="{ item }">
      <span class="w-28 truncate text-end text-p-sm text-ink-gray-5 sm:w-36">{{ item.parent }}</span>
      <span v-if="item.opens" class="lucide-chevron-right size-4 text-ink-gray-5 rtl:rotate-180" />
    </template>
  </Combobox>
  <NewCategoryDialog v-model:open="newCategoryOpen" :initial-title="newCategoryTitle" @created="pickCreated" />
</template>

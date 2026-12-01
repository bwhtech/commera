<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Button, Dropdown, ErrorMessage, FormControl } from 'frappe-ui'
import { useAdminAction, useAdminRead, trySubmit } from '../data/api'
import { MAX_PRODUCT_OPTIONS, variantLimitError } from '../data/optionSizes'
import { __ } from '../data/translation'
import AttributeMultiSelect from './AttributeMultiSelect.vue'
import EmptyState from './EmptyState.vue'
import FormDialog from './FormDialog.vue'

const props = defineProps({
  lockedFirst: { type: Boolean, default: false },
  summary: { type: String, default: '' },
})

const rows = defineModel({ type: Array, required: true })

const pickerOpen = defineModel('pickerOpen', { type: Boolean, default: false })
const attributeMenuOpen = ref(false)
watch(
  () => attributeMenuOpen.value || rows.value.some((row) => row.open),
  (open) => (pickerOpen.value = open),
)

const attributesRequest = useAdminRead('catalog.get_attributes')
const pickableAttributes = computed(() =>
  (attributesRequest.data ?? [])
    .filter((attribute) => attribute.is_option || attribute.name === 'Size')
    .map((attribute) => attribute.name),
)
const canAddOption = computed(() => rows.value.length < MAX_PRODUCT_OPTIONS)

function addOptionRow(attribute, values = []) {
  if (!canAddOption.value || rows.value.some((row) => row.attribute === attribute)) return
  rows.value.push({ attribute, values, open: false })
  attributeMenuOpen.value = false
}

function removeOptionRow(index) {
  rows.value.splice(index, 1)
}

const attributeMenu = computed(() => {
  const unpicked = pickableAttributes.value.filter((name) => !rows.value.some((row) => row.attribute === name))
  return [
    ...(unpicked.length
      ? [{ group: __('Options'), hideLabel: true, options: unpicked.map((name) => ({ label: name, onClick: () => addOptionRow(name) })) }]
      : []),
    {
      group: __('New option'),
      hideLabel: true,
      options: [{ label: __('Create new option'), icon: 'lucide-plus', onClick: addAttribute }],
    },
  ]
})

const createAttributeAction = useAdminAction('catalog.create_attribute')
const newOption = reactive({ open: false, name: '', values: '' })

function addAttribute() {
  Object.assign(newOption, { name: '', values: '' })
  newOption.open = true
}

async function saveAttribute() {
  const name = newOption.name.trim()
  if (!name || createAttributeAction.loading) return
  const created = await trySubmit(createAttributeAction, { name, values: newOption.values.trim() || undefined })
  if (!created) return
  newOption.open = false
  await attributesRequest.reload()
  const typedValues = newOption.values.split(',').map((value) => value.trim()).filter(Boolean)
  addOptionRow(createAttributeAction.data.name, [...new Set(typedValues)])
}

const limitError = computed(() => variantLimitError(rows.value))
</script>

<template>
  <EmptyState
    v-if="!rows.length"
    compact
    icon="lucide-list-plus"
    :title="__('No options yet')"
    :description="__('Add options like color or storage, up to {0}.', [MAX_PRODUCT_OPTIONS])"
  >
    <Dropdown v-model:open="attributeMenuOpen" :options="attributeMenu">
      <Button class="mt-1.5" icon-left="lucide-plus" :label="__('Add option', null, 'Product option')" />
    </Dropdown>
  </EmptyState>

  <div v-else class="space-y-4">
    <div v-for="(row, index) in rows" :key="row.attribute" class="flex items-end gap-2">
      <AttributeMultiSelect
        v-model="row.values"
        v-model:open="row.open"
        class="min-w-0 flex-1"
        :attribute="row.attribute"
        :label="row.attribute"
        :placeholder="__('Pick or type a {0}', [row.attribute.toLowerCase()])"
      />
      <Button
        v-if="!(lockedFirst && index === 0)"
        variant="ghost"
        icon="lucide-x"
        :aria-label="__('Remove {0}', [row.attribute])"
        @click="removeOptionRow(index)"
      />
    </div>

    <Dropdown v-if="canAddOption" v-model:open="attributeMenuOpen" :options="attributeMenu">
      <Button class="-ms-2" variant="ghost" icon-left="lucide-plus" :label="__('Add option', null, 'Product option')" />
    </Dropdown>

    <ErrorMessage v-if="limitError" :message="limitError" />
    <p v-else-if="props.summary" class="text-p-sm text-ink-gray-7 tabular-nums">{{ props.summary }}</p>
  </div>

  <FormDialog
    v-model:open="newOption.open"
    size="md"
    :title="__('New option')"
    :description="__('Adds an option every product in your store can use.')"
    :primary-label="__('Add option', null, 'Product option')"
    :primary-disabled="!newOption.name.trim()"
    :reason="newOption.name.trim() ? '' : __('Enter a name to continue.')"
    :loading="createAttributeAction.loading"
    :dirty="Boolean(newOption.name.trim() || newOption.values.trim())"
    @submit="saveAttribute"
  >
    <div class="space-y-4">
      <FormControl
        v-model="newOption.name"
        :label="__('Name')"
        :placeholder="__('Material')"
        required
        @keydown.enter.prevent="saveAttribute"
      />
      <FormControl
        v-model="newOption.values"
        :label="__('Values')"
        :placeholder="__('Cotton, Linen')"
        :description="__('Separate values with commas.')"
        @keydown.enter.prevent="saveAttribute"
      />
    </div>
  </FormDialog>
</template>

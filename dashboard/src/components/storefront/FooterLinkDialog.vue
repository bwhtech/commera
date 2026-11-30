<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Combobox, FormControl, toast } from 'frappe-ui'
import FormDialog from '../FormDialog.vue'
import { useDialogDraft } from '../../data/useDialogDraft'
import { __ } from '../../data/translation'

const props = defineProps({
  section: { type: Object, default: null },
  link: { type: Object, default: null },
  pages: { type: Array, default: () => [] },
  submit: { type: Function, required: true },
})

const open = defineModel('open', { type: Boolean, required: true })

const SOURCE_OPTIONS = [
  { label: __('Custom URL'), value: 'url' },
  { label: __('Existing page'), value: 'page' },
]

const emptyLink = () => ({ source: 'url', page: '', label: '', url: '' })

const { draft } = useDialogDraft('footer-link', () => ({ links: {} }))
const editedLink = reactive(emptyLink())
const saving = ref(false)

const isEdit = computed(() => Boolean(props.link))
const sectionKey = computed(() => props.section?.name ?? '')
const fields = computed(() => (isEdit.value ? editedLink : (draft.links[sectionKey.value] ?? editedLink)))

const isLink = (link) =>
  Boolean(link) && Object.keys(emptyLink()).every((field) => typeof link[field] === 'string')

const pageOptions = computed(() => props.pages.map((row) => ({ label: row.name, value: row.name })))

function pageUrl(route) {
  return route.startsWith('/') ? route : `/${route}`
}

watch(open, (isOpen) => {
  if (!isOpen) return
  if (!isEdit.value) {
    if (!isLink(draft.links[sectionKey.value])) draft.links[sectionKey.value] = emptyLink()
    return
  }
  Object.assign(editedLink, emptyLink(), { label: props.link.link_label ?? '', url: props.link.link_url ?? '' })
})

function resetDraft() {
  if (!isEdit.value) draft.links[sectionKey.value] = emptyLink()
}

function pickPage(name) {
  fields.value.page = name ?? ''
  const match = props.pages.find((row) => row.name === name)
  if (!match) return
  fields.value.label = match.name
  fields.value.url = pageUrl(match.route)
}

const missingReason = computed(() => {
  if (!fields.value.label.trim()) return __('Enter a label to continue.')
  if (!fields.value.url.trim()) return __('Enter a URL to continue.')
  return ''
})
const isDirty = computed(() =>
  isEdit.value
    ? fields.value.label !== (props.link.link_label ?? '') || fields.value.url !== (props.link.link_url ?? '')
    : Boolean(fields.value.label.trim() || fields.value.url.trim()),
)

async function save() {
  if (missingReason.value || saving.value) return
  saving.value = true
  try {
    const saved = await props.submit({ label: fields.value.label.trim(), url: fields.value.url.trim() })
    if (!saved) return

    resetDraft()
    open.value = false
    toast.success(isEdit.value ? __('Link saved') : __('Link added'))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    size="md"
    :title="isEdit ? __('Edit link') : __('Add a link')"
    :description="section ? __('In the {0} column.', [section.title]) : ''"
    :primary-label="isEdit ? __('Save') : __('Add')"
    :primary-disabled="Boolean(missingReason)"
    :reason="missingReason"
    :loading="saving"
    :dirty="isDirty"
    :keeps-draft="!isEdit"
    as-form
    @submit="save"
    @discard="resetDraft"
  >
    <div class="space-y-4">
      <FormControl
        v-if="!isEdit"
        v-model="fields.source"
        type="select"
        :label="__('Link source')"
        :options="SOURCE_OPTIONS"
        :description="__('Pick a page to fill the label and address in for you.')"
      />

      <Combobox
        v-if="fields.source === 'page'"
        :model-value="fields.page"
        :options="pageOptions"
        :label="__('Page')"
        :placeholder="__('Search pages')"
        @update:model-value="pickPage"
      />

      <FormControl v-model="fields.label" :label="__('Label')" required :placeholder="__('Shipping & returns')" />

      <FormControl
        v-model="fields.url"
        :label="__('URL')"
        required
        placeholder="/en/products"
        :description="__('Where this link sends shoppers.')"
      />
    </div>
  </FormDialog>
</template>

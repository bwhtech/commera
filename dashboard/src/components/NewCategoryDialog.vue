<script setup>
import { ref, watch } from 'vue'
import { FormControl } from 'frappe-ui'
import FormDialog from './FormDialog.vue'
import HsnPicker from './product/HsnPicker.vue'
import { trySubmit, useAdminAction } from '../data/api'
import { __ } from '../data/translation'

const props = defineProps({
  initialTitle: { type: String, default: '' },
  returnFocus: { type: Function, default: null },
})

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['created'])

const createAction = useAdminAction('catalog.create_category')

const title = ref('')
const hsnCode = ref('')

watch(open, (isOpen) => {
  if (!isOpen) return
  title.value = props.initialTitle
  hsnCode.value = ''
})

async function save() {
  const name = title.value.trim()
  if (!name || !hsnCode.value || createAction.loading) return
  if (await trySubmit(createAction, { title: name, top_level: 1, gst_hsn_code: hsnCode.value })) {
    open.value = false
    emit('created', createAction.data.name)
  }
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    size="md"
    :title="__('New category')"
    :primary-label="__('Add category')"
    :primary-disabled="!title.trim() || !hsnCode"
    :reason="!title.trim() ? __('Enter a name to continue.') : !hsnCode ? __('Choose an HSN / SAC code to continue.') : ''"
    :loading="createAction.loading"
    :dirty="Boolean(title.trim() || hsnCode)"
    :return-focus="returnFocus"
    @submit="save"
  >
    <div class="space-y-4">
      <FormControl v-model="title" :label="__('Name')" required />
      <HsnPicker v-model="hsnCode" :hint="title" required fill />
    </div>
  </FormDialog>
</template>

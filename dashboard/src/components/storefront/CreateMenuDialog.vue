<script setup>
import { computed, ref, watch } from 'vue'
import { FormControl } from 'frappe-ui'
import FormDialog from '../FormDialog.vue'
import { useAdminAction, trySubmit } from '../../data/api'
import { MENU_TYPES } from '../../data/menuList'
import { __ } from '../../data/translation'

const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['created'])

const createAction = useAdminAction('menus.create_menu')
const title = ref('')
const type = ref('Header')
const interacted = ref(false)
const hasTitle = computed(() => Boolean(title.value.trim()))

watch(open, (isOpen) => {
  if (!isOpen) return
  title.value = ''
  type.value = 'Header'
  interacted.value = false
})

watch(title, (next) => next && (interacted.value = true))

async function submit() {
  interacted.value = true
  if (!hasTitle.value || createAction.loading) return
  if (!(await trySubmit(createAction, { title: title.value.trim(), menu_type: type.value }))) return
  open.value = false
  emit('created', createAction.data)
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    :title="__('Create menu')"
    :description="__('To show it on your store, pick it in Theme.')"
    size="md"
    as-form
    :dirty="hasTitle"
    :primary-label="__('Create')"
    :primary-disabled="!hasTitle"
    :reason="interacted && !hasTitle ? __('Enter a name to continue.') : ''"
    :loading="createAction.loading"
    @submit="submit"
  >
    <div class="space-y-4">
      <!-- A browser drops Enter while Create is disabled, so ask here and show the reason. -->
      <div @keydown.enter="hasTitle || submit()">
        <FormControl v-model="title" type="text" :label="__('Name')" :placeholder="__('e.g. Main menu')" required />
      </div>
      <FormControl v-model="type" type="select" :label="__('Type')" :options="MENU_TYPES" />
    </div>
  </FormDialog>
</template>

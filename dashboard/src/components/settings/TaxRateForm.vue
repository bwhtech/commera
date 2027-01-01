<script setup>
import { reactive, useId } from 'vue'
import { Button, FormControl, SettingsBody, toast } from 'frappe-ui'
import { useAdminAction } from '../../data/api'
import { __ } from '../../data/translation'
import SettingsConfigHeader from './SettingsConfigHeader.vue'

const emit = defineEmits(['back', 'saved'])

const formId = useId()
const addAction = useAdminAction('taxes.add_tax_rate')
const values = reactive({ title: '', rate: '' })

async function save() {
  if (addAction.loading) return
  let settings
  try {
    settings = await addAction.submit({ ...values })
  } catch {
    return
  }
  toast.success(__('Tax rate added'))
  emit('saved', settings)
}
</script>

<template>
  <SettingsConfigHeader :title="__('Add tax rate')" :is-back-disabled="addAction.loading" @back="emit('back')">
    <template #actions>
      <Button
        type="submit"
        :form="formId"
        variant="solid"
        theme="gray"
        :loading="addAction.loading"
        :label="__('Save')"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <form :id="formId" class="grid grid-cols-1 gap-x-3 gap-y-4 py-3.5 sm:grid-cols-2" @submit.prevent="save">
      <FormControl v-model="values.title" type="text" :label="__('Name')" maxlength="100" required />
      <FormControl v-model="values.rate" type="text" inputmode="decimal" :label="__('Tax rate')" required>
        <template #suffix><span class="text-sm text-ink-gray-5">%</span></template>
      </FormControl>
    </form>
  </SettingsBody>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Button, Skeleton, dialog, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import AttributeValuesDialog from '../components/AttributeValuesDialog.vue'
import SwatchDot from '../components/SwatchDot.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import { useCreateQuery } from '../utils/useCreateQuery'

const attributesRequest = useAdminRead('catalog.get_attributes')
const attributes = computed(() => attributesRequest.data ?? [])

const createAction = useAdminAction('catalog.create_attribute')

function addAttribute() {
  dialog.prompt({
    title: __('New option'),
    message: __('Options are shared across products. Any product can turn one into a variant option.'),
    fields: [
      { name: 'name', label: __('Name'), required: true },
      { name: 'values', label: __('Values'), description: __('Comma separated') },
    ],
    confirmLabel: __('Create option'),
    cancelLabel: __('Cancel'),
    onConfirm: async ({ values }) => {
      const created = await trySubmit(createAction, { name: values.name, values: values.values })
      // A failure already toasted inside useAdminAction; the abbreviation guard cannot fire here,
      // because create_attribute generates every abbreviation fresh.
      if (!created) return
      toast.success(__('"{0}" created', [values.name]))
      attributesRequest.reload()
    },
  })
}

useCreateQuery(addAttribute)

const openAttribute = ref(null)
const valuesDialogOpen = ref(false)

function editAttribute(attribute) {
  openAttribute.value = attribute
  valuesDialogOpen.value = true
}
</script>

<template>
  <AppPageHeader :title="__('Options')">
    <template #actions>
      <Button :label="__('New option')" icon-left="lucide-plus" variant="solid" theme="gray" @click="addAttribute" />
    </template>
  </AppPageHeader>

  <PageBody width="narrow">
    <EmptyState
      v-if="attributesRequest.error && !attributesRequest.data"
      icon="lucide-triangle-alert"
      :title="__('Options could not be loaded')"
      :description="errorMessage(attributesRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="attributesRequest.loading" @click="attributesRequest.reload()" />
    </EmptyState>

    <div
      v-else-if="attributesRequest.loading && !attributesRequest.data"
      class="divide-y divide-outline-gray-1 border-y border-outline-gray-1"
    >
      <div v-for="row in 4" :key="row" class="flex items-start gap-4 py-4">
        <div class="min-w-0 flex-1">
          <Skeleton class="h-4 w-32 rounded-4" />
          <Skeleton class="mt-2 h-3.5 w-40 rounded-4" />
          <div class="mt-2 flex flex-wrap gap-1.5">
            <Skeleton class="h-5 w-12 rounded-4" />
            <Skeleton class="h-5 w-16 rounded-4" />
            <Skeleton class="h-5 w-10 rounded-4" />
          </div>
        </div>
      </div>
    </div>

    <div v-else-if="attributes.length" class="divide-y divide-outline-gray-1 border-y border-outline-gray-1">
      <!-- The whole row is the one button: a button nested inside a button-like row is invalid. -->
      <button
        v-for="attribute in attributes"
        :key="attribute.name"
        type="button"
        class="flex w-full items-start gap-4 rounded-4 px-2 py-4 text-start hover:bg-surface-gray-2 focus-visible:bg-surface-gray-2 focus-visible:outline-none"
        @click="editAttribute(attribute)"
      >
        <div class="min-w-0 flex-1">
          <p class="text-base text-ink-gray-8">{{ attribute.name }}</p>
          <p class="mt-1 text-sm text-ink-gray-5">{{ attribute.used_by === 1 ? __('Used by 1 product') : __('Used by {0} products', [attribute.used_by]) }}</p>
          <div class="mt-2 flex flex-wrap gap-1.5">
            <span
              v-for="value in attribute.values"
              :key="value.value"
              class="flex items-center gap-1.5 rounded-1 bg-surface-gray-2 px-1.5 py-0.5 text-sm text-ink-gray-7"
            >
              <SwatchDot
                v-if="value.color || value.image"
                :color="value.color"
                :image="value.image"
                :label="value.value"
                size="xs"
              />
              {{ value.value }}
            </span>
          </div>
        </div>
        <span class="flex size-7 shrink-0 items-center justify-center text-ink-gray-6" aria-hidden="true">
          <span class="lucide-pencil size-4" />
        </span>
      </button>
    </div>

    <EmptyState
      v-else
      icon="lucide-swatch-book"
      :title="__('No options yet')"
      :description="__('Options are the choices a shopper picks, like size, color, or format.')"
    >
      <Button :label="__('New option')" icon-left="lucide-plus" variant="solid" theme="gray" @click="addAttribute" />
    </EmptyState>
  </PageBody>

  <AttributeValuesDialog
    v-model:open="valuesDialogOpen"
    :attribute="openAttribute"
    @saved="attributesRequest.reload()"
  />
</template>

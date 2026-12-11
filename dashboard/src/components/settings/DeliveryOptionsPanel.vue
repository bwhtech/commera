<script setup>
import { ref, watch } from 'vue'
import { Badge, Button, SettingsBody, dialog, toast } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import EmptyState from '../EmptyState.vue'
import DeliveryOptionConfig from './DeliveryOptionConfig.vue'
import DeliveryOptionRow from './DeliveryOptionRow.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { isPriced, useDeliveryOptions } from '../../data/deliveryOptions'
import { __ } from '../../data/translation'

const props = defineProps({
  // Opening the Shipping tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const store = useDeliveryOptions()

// Two values: a new option has no row to name. A model, because the tab above has to know.
const editing = ref(null)
const editorOpen = defineModel('configuring', { type: Boolean, default: false })

watch(() => props.active, (isActive) => isActive && store.loadOnce(), { immediate: true })

function create() {
  editing.value = null
  editorOpen.value = true
}

function edit(option) {
  editing.value = option
  editorOpen.value = true
}

function closeEditor() {
  editorOpen.value = false
  editing.value = null
}

// Handed to the screen rather than called by it, so it owns no knowledge of the
// store — it collects answers and reports whether the save stuck.
async function saveOption(values, priceSteps) {
  return await store.mutate('save_delivery_option', {
    name: editing.value?.name ?? '',
    values,
    price_steps: priceSteps,
  })
}

async function toggle(option, enabled) {
  // Enabling an option the server considers incomplete is refused there, which is also
  // where the reason lives — nothing is pre-empted here.
  const saved = await store.mutate('toggle_delivery_option', {
    name: option.name,
    enabled: enabled ? 1 : 0,
  })
  if (!saved) return

  toast.success(enabled ? __('{0} is on', [option.title]) : __('{0} is off', [option.title]))
}

function confirmDelete(option) {
  dialog.confirm({
    title: __('Delete {0}?', [option.title]),
    message: __(
      'Shoppers stop being offered it at checkout. Orders already placed with it keep the name they were placed under.',
    ),
    theme: 'red',
    confirmLabel: __('Delete'),
    onConfirm: async () => {
      const saved = await store.mutate('delete_delivery_option', { name: option.name })
      if (!saved) return
      toast.success(__('{0} deleted', [option.title]))
    },
  })
}
</script>

<template>
  <!-- In-panel, not a dialog: Settings never stacks a second modal. -->
  <DeliveryOptionConfig
    v-if="editorOpen"
    :option="editing"
    :providers="store.providers.value"
    :currency="store.currency.value"
    :submit="saveOption"
    @back="closeEditor"
  />

  <template v-else>
    <SettingsPanelHeader
      :title="__('Delivery options')"
      :description="__('What shoppers pick at checkout.')"
    >
      <template #actions>
        <Badge
          v-if="store.options.value.length"
          :label="__('{0} of {1} on', [store.enabledCount.value, store.options.value.length])"
          theme="gray"
          variant="subtle"
        />
        <Button
          v-if="store.loaded.value"
          :label="__('Add option')"
          icon-left="lucide-plus"
          variant="solid"
          theme="gray"
          @click="create"
        />
      </template>
    </SettingsPanelHeader>

    <SettingsBody v-scroll-fade>
      <!-- A refused read must not read as "this store has no delivery options". -->
      <EmptyState
        v-if="store.loadError.value"
        compact
        icon="lucide-triangle-alert"
        :title="__('These could not be loaded')"
        :description="__('Shoppers are still offered whatever is stored. This panel just cannot say what.')"
      >
        <Button :label="__('Try again')" variant="subtle" theme="gray" @click="store.load()" />
      </EmptyState>

      <!-- Three lines, because an option row carries its name, its description and its price. -->
      <SettingsSkeleton
        v-else-if="store.loading.value && !store.options.value.length"
        :rows="3"
        :lines="3"
      />

      <EmptyState
        v-else-if="!store.options.value.length"
        compact
        icon="lucide-truck"
        :title="__('Checkout offers nothing to pick')"
        :description="__('There are no delivery options yet. Add one, and set what it costs the shopper.')"
      />

      <div v-else class="divide-y divide-outline-gray-1">
        <DeliveryOptionRow
          v-for="option in store.options.value"
          :key="option.name"
          :option="option"
          :busy="store.loading.value"
          :hidden="!isPriced(option)"
          @edit="edit"
          @delete="confirmDelete"
          @toggle="toggle(option, $event)"
        />
      </div>
    </SettingsBody>
  </template>
</template>

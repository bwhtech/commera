<script setup>
import { watch } from 'vue'
import { Alert, Button, SettingsBody } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsFieldRows from './SettingsFieldRows.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import EmptyState from '../EmptyState.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'
import { confirmInstallDemoData, installDemoDataAction } from '../../data/demoData'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const advanced = useAdminRead('settings.get_advanced_settings', { immediate: false })
const save = useAdminAction('settings.save_advanced_settings')

const { values, adopt, set, commit } = useSettingsAutosave(save)

function adoptSettings(data) {
  for (const group of data.groups) {
    adopt(Object.fromEntries(group.fields.map((field) => [field.fieldname, field.value])))
  }
}

watch(
  () => advanced.data,
  (data) => data && adoptSettings(data),
  { immediate: true },
)

watch(
  () => props.active,
  (isActive) => isActive && !advanced.isFinished && advanced.reload(),
  { immediate: true },
)

// The server answers with the fields it wrote, not with the screen, and a controller can rewrite
// a value on save — so the whole tab is re-read rather than assumed.
async function commitField(fieldname, value, label) {
  await commit(fieldname, value, label, () => advanced.reload())
}
</script>

<template>
  <SettingsPanelHeader
    :title="__('Advanced')"
    :description="__('Every remaining store setting, grouped as it appears in your books.')"
  />

  <SettingsBody v-scroll-fade>
    <!-- The warning is fixed text, so it stands from the first paint and the rows load in under it.
         Drawn only with the data, it arrived above a skeleton that had started 8px higher. -->
    <Alert
      class="mt-4"
      theme="amber"
      :title="__('These are setup values, not everyday settings')"
      :description="__('Changing one can break your storefront, so edit only what you recognise.')"
    />

    <EmptyState
      v-if="advanced.error && !advanced.data"
      compact
      class="mt-2"
      icon="lucide-triangle-alert"
      :title="__('Advanced settings could not be loaded')"
      :description="errorMessage(advanced.error)"
    >
      <Button :label="__('Try again')" :loading="advanced.loading" @click="advanced.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="advanced.loading && !advanced.data" class="mt-2" :rows="6" />

    <template v-else-if="advanced.data">
      <div class="mt-2 divide-y divide-outline-gray-1">
        <SettingsFieldRows
          :groups="advanced.data.groups"
          :values="values"
          link-options-path="settings.get_link_options"
          @update="set"
          @commit="commitField"
        />
      </div>

      <!-- Lists of rows rather than single values, so this says where they live instead of
           pretending it can edit them. -->
      <div v-if="advanced.data.child_tables.length" class="mt-8 border-t border-outline-gray-1 pt-6">
        <h3 class="text-base font-medium text-ink-gray-8">{{ __('Managed in Desk') }}</h3>
        <p class="mt-1 text-p-sm text-ink-gray-5">
          {{ __('These are lists rather than single values, so they are still edited on the Commera Settings form.') }}
        </p>
        <ul class="mt-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
          <li
            v-for="table in advanced.data.child_tables"
            :key="table.label"
            class="flex items-center justify-between gap-4 py-2.5"
          >
            <span class="text-base text-ink-gray-8">{{ table.label }}</span>
            <span class="text-sm text-ink-gray-5">{{ table.options }}</span>
          </li>
        </ul>
      </div>

      <!-- Hidden once the store has traded for itself: seeding overwrites the setup those
           orders were placed against, so the safe answer is not to offer it at all. -->
      <div v-if="advanced.data.can_install_demo_data" class="mt-8 border-t border-outline-gray-1 pt-6">
        <h3 class="text-base font-medium text-ink-gray-8">{{ __('Demo data') }}</h3>
        <p class="mt-1 text-p-sm text-ink-gray-5">
          {{ __('Fills an empty store with a demo catalogue, menu, footer, and banners so you can see how the storefront looks before you add your own products.') }}
        </p>
        <Button
          class="mt-3"
          variant="subtle"
          theme="red"
          :label="__('Install demo data')"
          :loading="installDemoDataAction.loading"
          @click="confirmInstallDemoData"
        />
      </div>
    </template>
  </SettingsBody>
</template>

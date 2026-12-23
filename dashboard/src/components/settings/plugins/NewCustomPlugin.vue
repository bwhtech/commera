<script setup>
import { computed, reactive, ref, useId, watch } from 'vue'
import { Button, Combobox, SettingsBody, TabButtons, TextInput } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import SettingsConfigHeader from '../SettingsConfigHeader.vue'
import SettingsSkeleton from '../SettingsSkeleton.vue'
import StackedSettingsRow from '../StackedSettingsRow.vue'
import PluginIconPicker from './PluginIconPicker.vue'
import { useAdminRead } from '../../../data/api'
import { customPluginActions } from '../../../data/customPlugins'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'

const emit = defineEmits(['back', 'created'])

const MODES = [
  { label: __('Create new'), value: 'create' },
  { label: __('Link a Studio app'), value: 'link' },
]

const formId = useId()
const mode = ref('create')
const values = reactive({ studioApp: '', title: '', icon: 'plug' })
const isSaving = ref(false)

const isLinking = computed(() => mode.value === 'link')
const canSave = computed(() => Boolean(values.title.trim() && (!isLinking.value || values.studioApp)))

const appsRequest = useAdminRead('custom_plugins.get_linkable_apps', { immediate: false })
const appOptions = computed(() =>
  (appsRequest.data ?? []).map((app) => ({
    value: app.name,
    label: app.title,
    description: app.is_published ? __('Published') : __('Not published yet'),
  })),
)

watch(isLinking, (isOn) => isOn && !appsRequest.data && appsRequest.reload())

// The app's own title is the likely name, until the user types another one.
watch(
  () => values.studioApp,
  (name, previousName) => {
    const titleOf = (app) => appsRequest.data?.find((each) => each.name === app)?.title
    if (!values.title.trim() || values.title === titleOf(previousName)) values.title = titleOf(name) ?? ''
  },
)

async function save() {
  if (!canSave.value || isSaving.value) return
  isSaving.value = true
  const title = values.title.trim()
  const created = isLinking.value
    ? await customPluginActions.call('link_studio_app', { studio_app: values.studioApp, title, icon: values.icon })
    : await createInStudio(title)
  // The panel replaces this form once it has read the new plugin, so the button keeps spinning until then.
  if (created) emit('created', created.name)
  else isSaving.value = false
}

// A browser blocks a tab opened after the answer, so it opens on the click and gets its address later.
async function createInStudio(title) {
  const tab = window.open('', '_blank')
  if (tab) tab.document.title = __('Opening Studio…')
  const created = await customPluginActions.call('create_custom_plugin', { title, icon: values.icon })
  if (!tab) return created
  if (created) {
    tab.opener = null
    tab.location.replace(created.studio_url)
  } else tab.close()
  return created
}
</script>

<template>
  <SettingsConfigHeader :title="__('New plugin')" @back="emit('back')">
    <template #actions>
      <Button
        type="submit"
        :form="formId"
        variant="solid"
        theme="gray"
        :label="isLinking ? __('Link app') : __('Create and open Studio')"
        :disabled="!canSave"
        :loading="isSaving"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <TabButtons v-model="mode" :options="MODES" :aria-label="__('How to add the plugin')" />
    <p class="mt-3 text-p-base text-ink-gray-6">
      {{
        isLinking
          ? __('Show an app that you already have in Studio. Its published pages become the pages of the plugin.')
          : __('Commera makes a Studio app with one starter page. The plugin stays a draft until you publish the app in Studio.')
      }}
    </p>

    <SettingsSkeleton v-if="isLinking && appsRequest.loading && !appsRequest.data" class="mt-2" :rows="2" />

    <EmptyState
      v-else-if="isLinking && appsRequest.error && !appsRequest.data"
      compact
      icon="lucide-triangle-alert"
      :title="__('Studio apps could not be loaded')"
      :description="errorMessage(appsRequest.error)"
    >
      <Button :label="__('Try again')" :loading="appsRequest.loading" @click="appsRequest.reload()" />
    </EmptyState>

    <EmptyState
      v-else-if="isLinking && !appOptions.length"
      compact
      icon="lucide-app-window"
      :title="__('No Studio apps to link')"
      :description="__('Every app you can link is already a plugin, or Studio has no apps yet.')"
    />

    <form v-else :id="formId" class="mt-2 divide-y divide-outline-gray-1" @submit.prevent="save">
      <StackedSettingsRow v-if="isLinking" :title="__('Studio app')">
        <Combobox
          v-model="values.studioApp"
          class="w-full"
          trigger="button"
          :options="appOptions"
          :placeholder="__('Pick an app')"
        />
      </StackedSettingsRow>
      <StackedSettingsRow :title="__('Name')" :description="__('What people see in the sidebar and in search.')">
        <TextInput v-model="values.title" maxlength="140" :placeholder="__('Returns tracker')" />
      </StackedSettingsRow>
      <div class="flex items-center justify-between gap-4 py-3.5">
        <p class="text-base-medium text-ink-gray-8">{{ __('Icon') }}</p>
        <PluginIconPicker v-model="values.icon" />
      </div>
    </form>
  </SettingsBody>
</template>

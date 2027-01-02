<script setup>
import { computed, nextTick, reactive, ref, useTemplateRef, watch } from 'vue'
import { Button, Combobox, SettingsBody, TabButtons, TextInput } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import SettingsSkeleton from '../SettingsSkeleton.vue'
import StackedSettingsRow from '../StackedSettingsRow.vue'
import PluginHeader from './PluginHeader.vue'
import PluginIconPicker from './PluginIconPicker.vue'
import PluginReadError from './PluginReadError.vue'
import { useInlineRead, useSettledError } from '../../../data/api'
import { customPluginActions } from '../../../data/customPlugins'
import { __ } from '../../../data/translation'

const emit = defineEmits(['back', 'created'])

const MODES = [
  { label: __('Create new'), value: 'create' },
  { label: __('Link a Studio app'), value: 'link' },
]

const mode = ref('create')
const values = reactive({ studioApp: '', title: '', icon: 'plug' })
const isSaving = ref(false)

const isLinking = computed(() => mode.value === 'link')
const canSave = computed(() => Boolean(values.title.trim() && (!isLinking.value || values.studioApp)))

const appsRequest = useInlineRead('custom_plugins.get_linkable_apps')
const appsError = useSettledError(appsRequest)
const appOptions = computed(() =>
  (appsRequest.data ?? []).map((app) => ({
    value: app.name,
    label: app.title,
    description: app.is_published ? __('Published') : __('Not published yet'),
  })),
)

const hasNothingToLink = computed(() => isLinking.value && appsRequest.data?.length === 0)

watch(isLinking, (isOn) => isOn && !appsRequest.data && appsRequest.reload())

// The app's own title is the likely name, until the user types another one.
watch(
  () => values.studioApp,
  (name, previousName) => {
    const titleOf = (app) => appsRequest.data?.find((each) => each.name === app)?.title
    if (!values.title.trim() || values.title === titleOf(previousName)) values.title = titleOf(name) ?? ''
  },
)

const nameInput = useTemplateRef('nameInput')
async function switchToCreate() {
  mode.value = 'create'
  await nextTick()
  nameInput.value.focus()
}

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
  <PluginHeader :title="__('New custom plugin')" @back="emit('back')" />

  <SettingsBody v-scroll-fade class="text-balance">
    <TabButtons v-model="mode" :options="MODES" :aria-label="__('How to add the plugin')" />
    <p v-if="!hasNothingToLink" class="mt-3 text-p-base text-ink-gray-6">
      {{
        isLinking
          ? __("Show an app from Studio. Its published pages become the plugin's pages.")
          : __('Start a Studio app with one page. It stays a draft until you publish it.')
      }}
    </p>

    <section>
      <PluginReadError
        v-if="isLinking && appsError && !appsRequest.data"
        :request="appsRequest"
        :error="appsError"
        :title="__('Studio apps could not be loaded')"
      />

      <SettingsSkeleton v-else-if="isLinking && !appsRequest.data" class="mt-2" :rows="2" />

      <EmptyState
        v-else-if="hasNothingToLink"
        compact
        icon="lucide-app-window"
        :title="__('No Studio apps to link')"
        :description="__('Every app you can link is already a plugin, or Studio has no apps yet.')"
      >
        <Button class="mt-2" :label="__('Create new')" @click="switchToCreate" />
      </EmptyState>

      <form v-else class="mt-2" @submit.prevent="save">
        <StackedSettingsRow v-if="isLinking" :title="__('Studio app')">
          <Combobox
            v-model="values.studioApp"
            class="w-full"
            size="md"
            trigger="button"
            :options="appOptions"
            :placeholder="__('Pick an app')"
          />
        </StackedSettingsRow>
        <StackedSettingsRow :title="__('Name and icon')" :description="__('What people see in the sidebar and in search.')">
          <div class="flex items-center gap-2">
            <PluginIconPicker v-model="values.icon" />
            <TextInput
              ref="nameInput"
              v-model="values.title"
              class="min-w-0 flex-1"
              size="md"
              maxlength="140"
              :placeholder="__('e.g. Returns tracker')"
            />
          </div>
        </StackedSettingsRow>
        <div class="flex justify-end pt-2">
          <Button
            type="submit"
            class="max-sm:w-full"
            variant="solid"
            theme="gray"
            size="md"
            :label="isLinking ? __('Link app') : __('Create and open Studio')"
            :disabled="!canSave"
            :loading="isSaving"
          />
        </div>
      </form>
    </section>
  </SettingsBody>
</template>

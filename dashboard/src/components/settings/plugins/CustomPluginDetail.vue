<script setup>
import { computed, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Badge, Button, Dropdown, SettingsBody, SettingsRow, Switch, TextInput, dialog, toast } from 'frappe-ui'
import ResponsiveButton from '../../ResponsiveButton.vue'
import SettingsPanelHeader from '../SettingsPanelHeader.vue'
import PluginIconPicker from './PluginIconPicker.vue'
import { useAdminAction } from '../../../data/api'
import { isAdmin } from '../../../data/boot'
import { stateBadge, stateNotice, toggleHiddenPage } from '../../../data/customPluginState'
import { customPluginActions } from '../../../data/customPlugins'
import { __ } from '../../../data/translation'
import { useSettingsAutosave } from '../../../data/useSettingsAutosave'
import { customPluginHome, findCustomPlugin, pluginPath } from '../../../ia/plugins'

const props = defineProps({
  // One row of custom_plugins.get_custom_plugins.
  plugin: { type: Object, required: true },
})

const emit = defineEmits(['back', 'changed'])

const router = useRouter()

const saveAction = useAdminAction('custom_plugins.update_custom_plugin')
const { values, stored, adopt, set, commit } = useSettingsAutosave(saveAction, {
  params: { name: props.plugin.name },
  preserveEdits: true,
})

watch(
  () => props.plugin,
  ({ title, icon, enabled, share_with_users, hidden_pages }) =>
    adopt({ title, icon, enabled, share_with_users, hidden_pages }),
  { immediate: true },
)

const badge = computed(() => stateBadge(props.plugin))
const notice = computed(() => stateNotice(props.plugin))

function save(field, value, label) {
  return commit(field, value, label, () => emit('changed'))
}

async function saveTitle() {
  // The input repeats its raw text on `change`, which would undo a value set here before it.
  await nextTick()
  const title = values.value.title.trim()
  if (title) save('title', title, __('Name'))
  else set('title', stored.value.title)
}

function setPageShown(page, isShown) {
  save('hidden_pages', toggleHiddenPage(values.value.hidden_pages, page.name, isShown), page.title)
}

// This page knows only the plugins it loaded with, so a plugin that went live since then needs a full load.
function openPlugin() {
  const { name } = props.plugin
  if (findCustomPlugin(name)?.state === 'live') return router.push(customPluginHome(name))
  window.location.assign(router.resolve(pluginPath(`custom/${name}`)).href)
}

function deletePlugin() {
  dialog.danger({
    title: __('Delete {0}?', [props.plugin.title]),
    message: __('The plugin leaves the dashboard for everyone. Its Studio app and pages stay, and you can link the app again later.'),
    confirmLabel: __('Delete plugin'),
    onConfirm: async () => {
      const { error } = await customPluginActions.attempt('delete_custom_plugin', { name: props.plugin.name })
      if (error) return
      emit('changed')
      emit('back')
      toast.success(__('Plugin deleted'))
    },
  })
}

const menu = [{ label: __('Delete plugin'), icon: 'lucide-trash-2', theme: 'red', onClick: deletePlugin }]
</script>

<template>
  <!-- The default slot, not #actions: frappe-ui's header drops #actions once a default slot is given. -->
  <SettingsPanelHeader>
    <div class="flex min-w-0 items-center gap-2">
      <Button variant="ghost" icon="lucide-arrow-left rtl:-scale-x-100" :label="__('Back to plugins')" @click="emit('back')" />
      <h2 class="min-w-0 truncate text-lg font-semibold text-ink-gray-8" :title="plugin.title">{{ plugin.title }}</h2>
      <Badge class="shrink-0" variant="subtle" v-bind="badge" />
      <div class="ms-auto flex shrink-0 items-center gap-2">
        <ResponsiveButton
          :variant="notice ? 'solid' : 'subtle'"
          :label="__('Open in Studio')"
          icon="lucide-external-link"
          :href="plugin.studio_url"
        />
        <ResponsiveButton
          v-if="plugin.can_open"
          variant="solid"
          :label="__('Open plugin')"
          icon="lucide-arrow-right rtl:-scale-x-100"
          icon-position="right"
          @click="openPlugin"
        />
        <Dropdown :options="menu" align="end">
          <Button icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
      </div>
    </div>
  </SettingsPanelHeader>

  <SettingsBody v-scroll-fade>
    <Alert v-if="notice" class="mb-2 !bg-surface-gray-2" v-bind="notice" />

    <div class="divide-y divide-outline-gray-1">
      <SettingsRow
        :title="__('Show in the dashboard')"
        :description="__('While this is off, the plugin is hidden from everyone. Its Studio app does not change.')"
      >
        <Switch
          size="sm"
          :model-value="values.enabled"
          @update:model-value="(isOn) => save('enabled', isOn, __('Show in the dashboard'))"
        />
      </SettingsRow>
      <SettingsRow :title="__('Share with Commera Users')">
        <template #description>
          {{
            isAdmin
              ? __('Commera Admins and System Managers always see it.')
              : __('Until you turn this on, only Commera Admins and System Managers see it, so you do not see it either.')
          }}
          {{ __('Any signed-in user can still open the published app at its own Studio address.') }}
        </template>
        <Switch
          size="sm"
          :model-value="values.share_with_users"
          @update:model-value="(isOn) => save('share_with_users', isOn, __('Share with Commera Users'))"
        />
      </SettingsRow>
      <SettingsRow :title="__('Name')">
        <TextInput
          class="w-full sm:w-72"
          maxlength="140"
          :model-value="values.title"
          @update:model-value="(title) => set('title', title)"
          @change="saveTitle"
        />
      </SettingsRow>
      <SettingsRow :title="__('Icon')">
        <PluginIconPicker :model-value="values.icon" @update:model-value="(icon) => save('icon', icon, __('Icon'))" />
      </SettingsRow>
    </div>

    <section class="mt-8">
      <h3 class="text-base font-medium text-ink-gray-8">{{ __('Pages in the sidebar') }}</h3>
      <p class="mt-1 text-p-sm text-ink-gray-5">
        {{
          plugin.pages.length
            ? __('A hidden page still opens from a link in the plugin or at its address.')
            : __('The pages you publish in Studio are listed here.')
        }}
      </p>
      <ul v-if="plugin.pages.length" class="mt-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
        <li v-for="page in plugin.pages" :key="page.name" class="flex items-center justify-between gap-4 py-2.5">
          <div class="min-w-0">
            <p class="truncate text-base text-ink-gray-8">{{ page.title }}</p>
            <p class="mt-0.5 truncate text-sm text-ink-gray-5" dir="ltr">{{ page.route }}</p>
          </div>
          <Switch
            size="sm"
            :aria-label="__('Show {0} in the sidebar', [page.title])"
            :model-value="!values.hidden_pages.includes(page.name)"
            @update:model-value="(isShown) => setPageShown(page, isShown)"
          />
        </li>
      </ul>
    </section>
  </SettingsBody>
</template>

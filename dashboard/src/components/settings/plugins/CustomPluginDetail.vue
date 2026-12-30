<script setup>
import { computed, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Badge, Button, Dropdown, SettingsBody, SettingsRow, Switch, TextInput, dialog, toast } from 'frappe-ui'
import StackedSettingsRow from '../StackedSettingsRow.vue'
import PluginHeader from './PluginHeader.vue'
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
// The next step is in Studio, so the notice carries the button.
const needsStudio = computed(() => ['draft', 'build_failed'].includes(props.plugin.state))
const studioAction = computed(() => ({
  label: __('Open in Studio'),
  iconLeft: 'lucide-external-link',
  variant: 'solid',
  theme: 'gray',
  href: props.plugin.studio_url,
}))

const audience = computed(() => {
  if (!values.value.enabled) return __('This applies once it shows in the dashboard.')
  if (props.plugin.state !== 'live') return __('This applies once the plugin is live.')
  return isAdmin ? __('Admins see it either way.') : __("While this is off, only admins see it. You don't.")
})

const pagesHelp = computed(() => {
  if (!props.plugin.pages.length) return __('The pages you publish in Studio are listed here.')
  if (!values.value.enabled) return __('These apply once the plugin shows in the dashboard.')
  if (props.plugin.state !== 'live') return __('These apply once the plugin is live.')
  return __('Off hides a page from the sidebar. Anyone signed in can still open its Studio link.')
})
// A published app stays open in Studio, so "off" must not read as closed to everyone.
const enabledHelp = computed(() => {
  if (values.value.enabled) {
    return props.plugin.pages.length
      ? __('Turning this off hides it from the dashboard, but its Studio link still works.')
      : __('While this is off, nobody sees it in the dashboard.')
  }
  return props.plugin.pages.length ? __('Nobody sees it here, but its Studio link still works.') : __('Nobody sees it here.')
})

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
  <PluginHeader :title="plugin.title" @back="emit('back')">
    <template #suffix><Badge class="shrink-0" variant="subtle" v-bind="badge" /></template>
    <template #actions>
      <Button
        v-if="plugin.can_open"
        variant="solid"
        theme="gray"
        :label="__('Open plugin')"
        icon-right="lucide-arrow-right rtl:-scale-x-100"
        @click="openPlugin"
      />
      <Dropdown :options="menu" align="end">
        <Button class="touch-target" icon="lucide-ellipsis" :label="__('More actions')" />
      </Dropdown>
    </template>
  </PluginHeader>

  <SettingsBody v-scroll-fade class="text-balance">
    <Alert
      v-if="notice"
      class="mb-2 !bg-surface-gray-2"
      v-bind="notice"
      :primary-action="needsStudio ? studioAction : undefined"
    />

    <div class="divide-y divide-outline-gray-1 border-b border-outline-gray-1">
      <StackedSettingsRow :class="{ '!pt-2': !notice }" :title="__('Name and icon')">
        <div class="flex items-center gap-2">
          <PluginIconPicker :model-value="values.icon" @update:model-value="(icon) => save('icon', icon, __('Icon'))" />
          <TextInput
            class="min-w-0 flex-1"
            size="md"
            maxlength="140"
            :model-value="values.title"
            @update:model-value="(title) => set('title', title)"
            @change="saveTitle"
          />
        </div>
      </StackedSettingsRow>
      <SettingsRow :title="__('Show in the dashboard')" :description="enabledHelp">
        <Switch
          class="touch-target"
          size="sm"
          :model-value="values.enabled"
          @update:model-value="(isOn) => save('enabled', isOn, __('Show in the dashboard'))"
        />
      </SettingsRow>
      <SettingsRow :title="__('Share with Commera Users')" :description="audience">
        <Switch
          class="touch-target"
          size="sm"
          :model-value="values.share_with_users"
          @update:model-value="(isOn) => save('share_with_users', isOn, __('Share with Commera Users'))"
        />
      </SettingsRow>
    </div>

    <section v-if="plugin.pages.length || !needsStudio" class="mt-6 sm:mt-8">
      <div class="flex min-h-7 flex-wrap items-center justify-between gap-2">
        <h3 class="text-base font-semibold text-ink-gray-8">{{ __('Pages in the sidebar') }}</h3>
        <Button
          v-if="!needsStudio"
          class="touch-target"
          size="sm"
          :label="__('Edit in Studio')"
          icon-left="lucide-external-link"
          :href="plugin.studio_url"
        />
      </div>
      <p class="mt-1 text-p-base text-ink-gray-6">{{ pagesHelp }}</p>
      <ul v-if="plugin.pages.length" class="mt-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
        <li v-for="page in plugin.pages" :key="page.name">
          <label class="flex cursor-pointer items-center justify-between gap-4 py-2.5">
            <span class="min-w-0">
              <span class="block break-words text-base text-ink-gray-8">{{ page.title }}</span>
              <span class="mt-0.5 block break-words text-sm text-ink-gray-6"><bdi dir="ltr">{{ page.route }}</bdi></span>
            </span>
            <Switch
              size="sm"
              :aria-label="__('Show {0} in the sidebar', [page.title])"
              :model-value="!values.hidden_pages.includes(page.name)"
              @update:model-value="(isShown) => setPageShown(page, isShown)"
            />
          </label>
        </li>
      </ul>
    </section>
  </SettingsBody>
</template>

<script setup>
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { Button, SettingsBody } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import AppPluginDetail from './plugins/AppPluginDetail.vue'
import AppPluginList from './plugins/AppPluginList.vue'
import CustomPluginDetail from './plugins/CustomPluginDetail.vue'
import CustomPluginList from './plugins/CustomPluginList.vue'
import NewCustomPlugin from './plugins/NewCustomPlugin.vue'
import SidebarReloadBar from './plugins/SidebarReloadBar.vue'
import { useInlineRead } from '../../data/api'
import { canBuildCustomPlugins, isSystemManager } from '../../data/boot'
import { useCustomPlugins } from '../../data/customPlugins'
import { __ } from '../../data/translation'
import { onSettingsClose } from '../../ia/settings'

const props = defineProps({
  active: { type: Boolean, default: false },
})

// The app plugin endpoints are for System Managers, so another builder's panel never calls them.
const showsAppPlugins = isSystemManager || !canBuildCustomPlugins

const pluginsRequest = useInlineRead('plugins.get_plugins')
const plugins = computed(() => pluginsRequest.data ?? [])

watch(
  () => props.active,
  (isActive) => isActive && showsAppPlugins && !pluginsRequest.isFinished && pluginsRequest.reload(),
  { immediate: true },
)

const {
  request: customRequest,
  plugins: customPlugins,
  isSidebarStale,
  reload: reloadCustomPlugins,
} = useCustomPlugins(() => canBuildCustomPlugins && props.active)
const customName = ref(null)
const isAdding = ref(false)
const currentCustom = computed(() => customPlugins.value.find((plugin) => plugin.name === customName.value) ?? null)

// Going back returns focus to what opened the screen.
const lastOpened = ref(null)
const addButton = useTemplateRef('addButton')

const openApp = ref(null)
const currentApp = computed(() => plugins.value.find((plugin) => plugin.app === openApp.value) ?? null)
onSettingsClose(() => {
  openApp.value = null
  closeCustomPlugin()
})

// The form stays until the list has the new plugin, so the plugin list does not flash in between.
function openNewPlugin(name) {
  customName.value = name
  reloadCustomPlugins()
}

// The plugin exists by now, so a failed read moves on to the list, where trying again opens it.
watch(
  () => customRequest.error,
  (error) => error && customName.value && (isAdding.value = false),
)

function addPlugin() {
  customName.value = null
  isAdding.value = true
}

function closeCustomPlugin() {
  customName.value = null
  isAdding.value = false
}

function backFromCustom() {
  lastOpened.value = customName.value
  closeCustomPlugin()
}

function backFromApp() {
  lastOpened.value = openApp.value
  openApp.value = null
}

async function backFromNew() {
  lastOpened.value = null
  isAdding.value = false
  await nextTick()
  addButton.value.$el.focus()
}
</script>

<template>
  <CustomPluginDetail
    v-if="currentCustom"
    :key="currentCustom.name"
    :plugin="currentCustom"
    @back="backFromCustom"
    @changed="reloadCustomPlugins"
  />

  <NewCustomPlugin v-else-if="isAdding" @back="backFromNew" @created="openNewPlugin" />

  <AppPluginDetail
    v-else-if="currentApp"
    :key="currentApp.app"
    :plugin="currentApp"
    @back="backFromApp"
    @changed="pluginsRequest.reload()"
  />

  <template v-else>
    <SettingsPanelHeader
      class="text-balance"
      :title="__('Plugins')"
      :description="
        canBuildCustomPlugins
          ? __('Tools that you build here or install as apps.')
          : __('Plugins installed alongside Commera, and what they add to it.')
      "
    >
      <template v-if="canBuildCustomPlugins" #actions>
        <Button ref="addButton" variant="solid" theme="gray" icon-left="lucide-plus" :label="__('New custom plugin')" @click="addPlugin" />
      </template>
    </SettingsPanelHeader>

    <SettingsBody v-scroll-fade class="text-balance">
      <section v-if="canBuildCustomPlugins" class="mb-8 mt-3">
        <h3 v-if="showsAppPlugins" tabindex="-1" class="text-base font-semibold text-ink-gray-8">{{ __('Custom plugins') }}</h3>
        <CustomPluginList
          :request="customRequest"
          :plugins="customPlugins"
          :is-incomplete="Boolean(customName)"
          :last-opened="lastOpened"
          @open="(name) => (customName = name)"
        />
      </section>

      <section v-if="showsAppPlugins" class="mt-3">
        <h3 v-if="canBuildCustomPlugins" tabindex="-1" class="text-base font-semibold text-ink-gray-8">{{ __('App plugins') }}</h3>
        <AppPluginList :request="pluginsRequest" :plugins="plugins" :last-opened="lastOpened" @open="(app) => (openApp = app)" />
      </section>
    </SettingsBody>
  </template>

  <SidebarReloadBar :is-shown="isSidebarStale" />
</template>

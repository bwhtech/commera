<script setup>
import { computed, ref, watch } from 'vue'
import { Button, SettingsBody, SettingsRow, Skeleton, Switch, TabButtons, toast } from 'frappe-ui'
import SettingsConfigHeader from './SettingsConfigHeader.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import AppPluginList from './plugins/AppPluginList.vue'
import CustomPluginDetail from './plugins/CustomPluginDetail.vue'
import CustomPluginList from './plugins/CustomPluginList.vue'
import NewCustomPlugin from './plugins/NewCustomPlugin.vue'
import SidebarReloadBar from './plugins/SidebarReloadBar.vue'
import EmptyState from '../EmptyState.vue'
import ListPagination from '../ListPagination.vue'
import ResponsiveButton from '../ResponsiveButton.vue'
import StatusBadge from '../StatusBadge.vue'
import { useAdminAction, useAdminRead, trySubmit } from '../../data/api'
import { canBuildCustomPlugins, isSystemManager } from '../../data/boot'
import { useCustomPlugins } from '../../data/customPlugins'
import { eventLabel, statusKey, timeLabel, useDeliveryRetry } from '../../data/pluginEvents'
import { __ } from '../../data/translation'
import { pluginSettingsTabs, placeLabel, settingsTabValue } from '../../ia/plugins'
import { onSettingsClose, settings } from '../../ia/settings'
import { orderRoute } from '../../ia/routes'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const DELIVERY_TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Failed'), value: 'Failed' },
]

// The app plugin endpoints are for System Managers, so another builder's panel never calls them.
const showsAppPlugins = isSystemManager || !canBuildCustomPlugins

const pluginsRequest = useAdminRead('plugins.get_plugins', { immediate: false })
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

const configuring = ref(null)
onSettingsClose(() => {
  configuring.value = null
  closeCustomPlugin()
})
const current = computed(() => plugins.value.find((app) => app.app === configuring.value) ?? null)
const settingsTab = computed(() =>
  pluginSettingsTabs().find((tab) => tab.value === settingsTabValue(configuring.value)),
)

const deliveryStatus = ref('all')
const page = ref(1)
const pageSize = ref(20)

const deliveriesRequest = useAdminRead('plugins.get_plugin_deliveries', {
  params: () => ({
    app: configuring.value,
    status: deliveryStatus.value === 'all' ? undefined : deliveryStatus.value,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  immediate: false,
})
const deliveries = computed(() => deliveriesRequest.data?.rows ?? [])

watch([configuring, deliveryStatus, pageSize], () => (page.value = 1))
watch([configuring, deliveryStatus, page, pageSize], () => configuring.value && deliveriesRequest.reload())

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

function openPlugin(app) {
  deliveryStatus.value = app.failed_deliveries ? 'Failed' : 'all'
  configuring.value = app.app
}

const { retrying: retryingDelivery, retry: retryDeliveries } = useDeliveryRetry(() => {
  deliveriesRequest.reload()
  pluginsRequest.reload()
})

function retry(row) {
  return retryDeliveries(row.delivery, row.app, [row.delivery])
}

const storefrontSave = useAdminAction('plugins.set_storefront_enabled')

// Saves on change like every settings switch; a refused save puts the switch back.
async function setStorefront(enabled) {
  const plugin = current.value
  plugin.storefront = enabled
  const saved = await trySubmit(storefrontSave, { app: plugin.app, enabled })
  if (!saved) {
    plugin.storefront = !enabled
    return
  }
  toast.success(
    enabled ? __('{0} now runs on your storefront', [plugin.title]) : __('{0} is off your storefront', [plugin.title]),
  )
}
</script>

<template>
  <CustomPluginDetail
    v-if="currentCustom"
    :key="currentCustom.name"
    :plugin="currentCustom"
    @back="closeCustomPlugin"
    @changed="reloadCustomPlugins"
  />

  <NewCustomPlugin v-else-if="isAdding" @back="isAdding = false" @created="openNewPlugin" />

  <template v-else-if="!current">
    <SettingsPanelHeader
      :title="__('Plugins')"
      :description="
        canBuildCustomPlugins
          ? __('Tools that you build here or install as apps.')
          : __('Plugins installed alongside Commera, and what they add to it.')
      "
    >
      <template v-if="canBuildCustomPlugins" #actions>
        <Button variant="solid" theme="gray" icon-left="lucide-plus" :label="__('New plugin')" @click="addPlugin" />
      </template>
    </SettingsPanelHeader>

    <SettingsBody v-scroll-fade>
      <section v-if="canBuildCustomPlugins" :class="{ 'mb-8': showsAppPlugins }">
        <h3 v-if="showsAppPlugins" class="text-base font-medium text-ink-gray-8">{{ __('Custom plugins') }}</h3>
        <CustomPluginList
          :request="customRequest"
          :plugins="customPlugins"
          :is-incomplete="Boolean(customName)"
          @open="(name) => (customName = name)"
        />
      </section>

      <section v-if="showsAppPlugins">
        <h3 v-if="canBuildCustomPlugins" class="text-base font-medium text-ink-gray-8">{{ __('App plugins') }}</h3>
        <AppPluginList :request="pluginsRequest" :plugins="plugins" @open="openPlugin" />
      </section>
    </SettingsBody>
  </template>

  <template v-else>
    <SettingsConfigHeader
      :title="current.title"
      :description="current.version ? __('Version {0}', [current.version]) : current.app"
      @back="configuring = null"
    >
      <template v-if="settingsTab" #actions>
        <ResponsiveButton :label="__('Open settings')" icon="lucide-settings" @click="settings.tab = settingsTab.value" />
      </template>
    </SettingsConfigHeader>

    <SettingsBody v-scroll-fade>
      <SettingsRow
        v-if="current.storefront !== null"
        class="mt-2 border-b border-outline-gray-1"
        :title="__('Run on the storefront')"
        :description="
          __(
            'This plugin adds scripts or blocks to your store pages, such as a popup or a banner. They load only while this is on.',
          )
        "
      >
        <Switch
          size="sm"
          :model-value="current.storefront"
          :disabled="storefrontSave.loading"
          @update:model-value="setStorefront"
        />
      </SettingsRow>

      <section class="mt-2">
        <h3 class="text-base font-medium text-ink-gray-8">{{ __('What it adds') }}</h3>
        <ul
          v-if="current.entries.length || current.problems.length"
          class="mt-2 divide-y divide-outline-gray-1 border-y border-outline-gray-1"
        >
          <li v-for="entry in current.entries" :key="`${entry.place}/${entry.name}`" class="py-2.5">
            <div class="flex items-baseline justify-between gap-3">
              <p class="min-w-0 truncate text-base text-ink-gray-8">{{ entry.label }}</p>
              <p class="shrink-0 text-sm text-ink-gray-5">{{ placeLabel(entry.place) }}</p>
            </div>
            <p v-if="entry.error" class="mt-1 text-p-sm text-ink-red-6">{{ entry.error }}</p>
          </li>
          <li v-for="problem in current.problems" :key="problem" class="py-2.5 text-p-sm text-ink-red-6">
            {{ problem }}
          </li>
        </ul>
        <p v-else class="mt-1 text-p-sm text-ink-gray-5">{{ __('Nothing on the dashboard. It may still listen to orders.') }}</p>
      </section>

      <section class="mt-8">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-medium text-ink-gray-8">{{ __('Recent deliveries') }}</h3>
          <TabButtons v-model="deliveryStatus" size="sm" :options="DELIVERY_TABS" />
        </div>
        <p class="mt-1 text-p-sm text-ink-gray-5">{{ __('Each time an order changes, Commera tells the plugin. A failed send can be retried.') }}</p>

        <div v-if="deliveriesRequest.loading && !deliveriesRequest.data" class="mt-3 space-y-3" aria-hidden="true">
          <Skeleton v-for="row in 3" :key="row" class="h-10 w-full rounded-4" />
        </div>

        <EmptyState
          v-else-if="!deliveries.length"
          compact
          :icon="deliveryStatus === 'Failed' ? 'lucide-circle-check' : 'lucide-send'"
          :title="deliveryStatus === 'Failed' ? __('Nothing failed') : __('No deliveries yet')"
          :description="
            deliveryStatus === 'Failed'
              ? __('Every order update reached this plugin.')
              : __('This plugin has not been sent an order update.')
          "
        />

        <template v-else>
          <ul class="mt-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
            <li v-for="row in deliveries" :key="row.delivery" class="flex items-center gap-3 py-2.5">
              <div class="min-w-0 flex-1">
                <p class="truncate text-base text-ink-gray-8">{{ eventLabel(row.event) }}</p>
                <p class="mt-0.5 flex min-w-0 gap-1 text-sm text-ink-gray-5">
                  <router-link
                    v-if="row.reference_doctype === 'Sales Order'"
                    :to="orderRoute(row.reference_name)"
                    class="min-w-0 truncate font-medium text-ink-gray-7 hover:underline"
                  >
                    {{ row.reference_name }}
                  </router-link>
                  <span v-else class="min-w-0 truncate">{{ row.reference_name }}</span>
                  <span class="shrink-0">· {{ timeLabel(row) }}</span>
                </p>
              </div>
              <StatusBadge class="shrink-0" :status="statusKey(row)" />
              <Button
                v-if="row.status === 'Failed' && row.can_retry"
                class="shrink-0"
                size="sm"
                :label="__('Retry')"
                icon-left="lucide-rotate-cw"
                :loading="retryingDelivery === row.delivery"
                :disabled="Boolean(retryingDelivery)"
                @click="retry(row)"
              />
            </li>
          </ul>
          <ListPagination v-model:page="page" v-model:page-size="pageSize" :total="deliveriesRequest.data.total" />
        </template>
      </section>
    </SettingsBody>
  </template>

  <SidebarReloadBar :is-shown="isSidebarStale" />
</template>

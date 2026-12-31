<script setup>
import { computed, ref, watch } from 'vue'
import { Alert, Button, SettingsBody, dialog, toast } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import EmptyState from '../EmptyState.vue'
import DeliveryOptionConfig from './DeliveryOptionConfig.vue'
import IntegrationConfig from './IntegrationConfig.vue'
import ShippingRuleRowConfig from './ShippingRuleRowConfig.vue'
import DeliveryTest from './DeliveryTest.vue'
import ShippingRuleTable from './ShippingRuleTable.vue'
import ShippingServicesList from './ShippingServicesList.vue'
import { useDeliveryOptions } from '../../data/deliveryOptions'
import { errorMessage } from '../../data/errors'
import { shippingIntegrations } from '../../data/integrations'
import { __ } from '../../data/translation'
import { onSettingsClose } from '../../ia/settings'
import { captureEvent } from '../../telemetry'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const store = useDeliveryOptions()
const carriers = shippingIntegrations

const screen = ref(null)
onSettingsClose(() => (screen.value = null))

watch(
  () => props.active,
  (isActive) => {
    if (!isActive) return
    store.loadOnce()
    carriers.loadOnce()
  },
  { immediate: true },
)

const offline = computed(() => store.offlineProvider.value)

const groups = computed(() => {
  const servicesByProvider = {}
  for (const option of store.options.value) {
    const provider = option.provider || offline.value
    ;(servicesByProvider[provider] ??= []).push(option)
  }

  const offlineGroup = {
    key: 'offline',
    provider: offline.value,
    label: offline.value || __('Offline'),
    subtitle: __('You or a local courier'),
    services: servicesByProvider[offline.value] ?? [],
    canAdd: Boolean(offline.value),
  }

  const cards = carriers.cards.value
  const carrierGroup = (card) => {
    const connected = Boolean(card.enabled)
    const needsKeys = connected && card.missing?.length > 0
    return {
      key: card.slug,
      card,
      provider: card.label,
      label: card.label,
      subtitle: connected ? '' : card.blurb,
      connected,
      dimmed: !connected,
      badge: !card.available
        ? { label: __('Not installed'), theme: 'gray' }
        : needsKeys
          ? { label: __('Keys missing'), theme: 'amber' }
          : null,
      services: servicesByProvider[card.label] ?? [],
      canAdd: connected,
    }
  }

  const known = new Set([offline.value, ...cards.map((card) => card.label)])
  const otherGroups = Object.keys(servicesByProvider)
    .filter((provider) => !known.has(provider))
    .map((provider) => ({
      key: `profile:${provider}`,
      provider,
      label: provider,
      services: servicesByProvider[provider],
      canAdd: store.providers.value.includes(provider),
    }))

  return [
    ...cards.filter((card) => card.enabled).map(carrierGroup),
    ...otherGroups,
    ...cards.filter((card) => !card.enabled).map(carrierGroup),
    offlineGroup,
  ]
})

const currentCarrier = computed(() =>
  screen.value?.kind === 'carrier'
    ? (carriers.cards.value.find((card) => card.slug === screen.value.slug) ?? null)
    : null,
)

function openCarrier(slug, turningOn = false) {
  screen.value = { kind: 'carrier', slug, turningOn }
  const card = currentCarrier.value
  if (card) {
    captureEvent('provider_opened', {
      kind: carriers.kind,
      provider: card.ships_with_commera ? slug : 'other',
    })
  }
}

async function setCarrier(card, enabled) {
  if (enabled && card.missing?.length) {
    openCarrier(card.slug, true)
    return
  }
  const saved = await carriers.save(card.slug, enabled, {})
  if (!saved) return

  await store.load()
  toast.success(saved.enabled ? __('{0} is on', [saved.label]) : __('{0} is off', [saved.label]))
}

async function saveCarrier(values) {
  const turningOn = screen.value.turningOn
  const saved = await carriers.save(currentCarrier.value.slug, turningOn || currentCarrier.value.enabled, values)
  if (!saved) return

  screen.value = null
  await store.load()
  toast.success(turningOn ? __('{0} is on', [saved.label]) : __('{0} saved', [saved.label]))
}

function addRow(draft = null) {
  const enabled = store.options.value.filter((option) => option.enabled)
  if (!draft && enabled.length === 1) draft = { shipping_service: enabled[0].name }
  screen.value = { kind: 'row', row: null, draft }
}

function editRow(row) {
  screen.value = { kind: 'row', row, draft: null }
}

function addService(provider, returnTo = null) {
  screen.value = { kind: 'service', option: null, provider, returnTo }
}

function editService(option) {
  screen.value = { kind: 'service', option, provider: option.provider, returnTo: null }
}

async function saveRow(values) {
  return await store.mutate('save_shipping_rule_row', { name: screen.value.row?.name ?? '', values })
}

async function deleteRow() {
  return await store.mutate('delete_shipping_rule_row', { name: screen.value.row.name })
}

async function saveService(values) {
  return await store.mutate('save_delivery_option', { name: screen.value.option?.name ?? '', values })
}

function serviceSaved(name) {
  const returnTo = screen.value.returnTo
  screen.value = returnTo ? { ...returnTo, draft: { ...returnTo.draft, shipping_service: name } } : null
}

function newServiceFromRow(draft) {
  addService(offline.value, { ...screen.value, draft })
}

async function toggleService(option, enabled) {
  const saved = await store.mutate('toggle_delivery_option', { name: option.name, enabled: enabled ? 1 : 0 })
  if (!saved) return

  toast.success(enabled ? __('{0} is on', [option.title]) : __('{0} is off', [option.title]))
}

function reloadShipping() {
  store.load()
  if (carriers.loadError.value) carriers.load()
}

function confirmDeleteService(option) {
  dialog.confirm({
    title: __('Delete {0}?', [option.title]),
    message: __(
      'Shoppers stop being offered it at checkout, and its rule rows go with it. Orders already placed with it keep the name they were placed under.',
    ),
    theme: 'red',
    confirmLabel: __('Delete service'),
    onConfirm: async () => {
      const saved = await store.mutate('delete_delivery_option', { name: option.name })
      if (!saved) return
      toast.success(__('{0} deleted', [option.title]))
    },
  })
}
</script>

<template>
  <div v-if="screen" class="flex min-h-0 flex-1 flex-col">
    <ShippingRuleRowConfig
      v-if="screen.kind === 'row'"
      :key="screen.draft?.shipping_service ?? screen.row?.name ?? 'new'"
      :row="screen.row"
      :draft="screen.draft"
      :options="store.options.value"
      :offline-provider="offline"
      :currency="store.currency.value"
      :submit="saveRow"
      :remove="deleteRow"
      @back="screen = null"
      @new-service="newServiceFromRow"
    />

    <DeliveryOptionConfig
      v-else-if="screen.kind === 'service'"
      :option="screen.option"
      :provider="screen.provider"
      :providers="store.providers.value"
      :offline-provider="offline"
      :currency="store.currency.value"
      :submit="saveService"
      @back="screen = screen.returnTo"
      @saved="serviceSaved"
    />

    <IntegrationConfig
      v-else-if="currentCarrier"
      :card="currentCarrier"
      :turning-on="screen.turningOn"
      :saving="carriers.loading.value"
      @back="screen = null"
      @save="saveCarrier"
    />
  </div>

  <div v-else v-scroll-fade class="flex min-h-0 flex-1 flex-col overflow-y-auto">
    <template v-if="store.loadError.value && !store.loaded.value">
      <SettingsPanelHeader :title="__('Shipping')" />
      <SettingsBody>
        <EmptyState
          v-if="store.loadError.value?.type === 'PermissionError'"
          compact
          icon="lucide-lock"
          :title="__('Hidden from your role')"
          :description="__('Shipping services, carriers, and shipping rules are only managed by a site admin.')"
        />
        <EmptyState
          v-else
          compact
          icon="lucide-triangle-alert"
          :title="__('Shipping settings could not be loaded')"
          :description="errorMessage(store.loadError.value, __('Shoppers are still offered your saved shipping options. Try again.'))"
        >
          <Button
            :label="__('Try again')"
            variant="subtle"
            theme="gray"
            :loading="store.loading.value"
            @click="reloadShipping"
          />
        </EmptyState>
      </SettingsBody>
    </template>

    <template v-else>
      <div class="shrink-0 [&_[data-slot=scroll-area-viewport]]:pb-0">
        <SettingsPanelHeader
          :title="__('Shipping services')"
          :description="__('The ways you ship, grouped by who delivers. Use them in the rule below.')"
        />
        <SettingsBody>
          <SettingsSkeleton v-if="!store.loaded.value" :rows="3" :lines="2" />
          <template v-else>
            <Alert
              v-if="carriers.loadError.value"
              class="mb-4"
              theme="amber"
              :title="__('Carriers could not be loaded')"
              :description="errorMessage(carriers.loadError.value)"
              :primary-action="
                carriers.loadError.value?.type === 'PermissionError'
                  ? undefined
                  : { label: __('Try again'), loading: carriers.loading.value, onClick: () => carriers.load() }
              "
            />
            <DeliveryTest :country="store.country.value" :currency="store.currency.value" />
            <ShippingServicesList
              :groups="groups"
              :row-counts="store.rowCounts.value"
              :busy="store.loading.value || carriers.loading.value"
              @add-service="addService"
              @edit="editService"
              @delete="confirmDeleteService"
              @toggle="toggleService"
              @add-to-rule="(option) => addRow({ shipping_service: option.name })"
              @configure="openCarrier"
              @connect="(card) => setCarrier(card, true)"
              @toggle-carrier="setCarrier"
            />
          </template>
        </SettingsBody>
      </div>
      <div class="shrink-0">
        <SettingsPanelHeader
          :title="__('Shipping rule')"
          :description="__('What checkout charges. Each row prices one service by order total.')"
        >
          <template #actions>
            <Button
              v-if="store.loaded.value"
              :label="__('Add row')"
              icon-left="lucide-plus"
              variant="solid"
              theme="gray"
              @click="addRow()"
            />
          </template>
        </SettingsPanelHeader>

        <SettingsBody>
          <SettingsSkeleton v-if="!store.loaded.value" :rows="3" :lines="1" />

          <EmptyState
            v-else-if="!store.ruleRows.value.length"
            compact
            icon="lucide-receipt"
            :title="__('No rule rows yet')"
            :description="__('Checkout shows only services with a live price. Add a row to charge for the rest.')"
          />

          <ShippingRuleTable v-else :rows="store.ruleRows.value" :options="store.options.value" @edit="editRow" />
        </SettingsBody>
      </div>
    </template>
  </div>
</template>

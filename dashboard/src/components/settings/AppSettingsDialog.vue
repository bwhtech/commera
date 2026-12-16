<script setup>
import { computed, ref, watch } from 'vue'
import { ConfigProvider } from 'reka-ui'
import { direction, isMcpSettingsAvailable } from '../../data/boot'
import {
  Button,
  Icon,
  SettingsBody,
  SettingsContent,
  SettingsDialog,
  SettingsNavGroup,
  SettingsNavItem,
  SettingsPanel,
  SettingsSidebar,
} from 'frappe-ui'
import AdvancedSettings from './AdvancedSettings.vue'
import AiAgentsSettings from './AiAgentsSettings.vue'
import AppearancePicker from './AppearancePicker.vue'
import AppsSettings from './AppsSettings.vue'
import CloudSettingsPanel from './CloudSettingsPanel.vue'
import CashOnDeliverySettings from './CashOnDeliverySettings.vue'
import CheckoutSettings from './CheckoutSettings.vue'
import B2BSettings from './B2BSettings.vue'
import CustomerEmailsSettings from './CustomerEmailsSettings.vue'
import PluginSettingsPanel from './PluginSettingsPanel.vue'
import GeneralSettings from './GeneralSettings.vue'
import PluginsSettings from './PluginsSettings.vue'
import IntegrationTabPanel from './IntegrationTabPanel.vue'
import LanguagesSettings from './LanguagesSettings.vue'
import LocationsSettings from './LocationsSettings.vue'
import MarketsSettings from './markets/MarketsSettings.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import ShippingSections from './ShippingSections.vue'
import TaxSettings from './TaxSettings.vue'
import WebhooksSettings from './webhooks/WebhooksSettings.vue'
import { isCloudBillingAvailable, refreshBilling } from '../../data/cloudBilling'
import { isCloudDomainsAvailable, refreshDomains } from '../../data/cloudDomains'
import { paymentIntegrations, shippingIntegrations } from '../../data/integrations'
import { marketStore } from '../../data/markets'
import { pickupLocations } from '../../data/pickupLocations'
import { webhookStore } from '../../data/webhooks'
import { ShippingIcon } from '../../ia/moduleIcons'
import { pluginSettingsTabs } from '../../ia/plugins'
import { settings } from '../../ia/settings'
import { useIsMobile } from '../../utils/useIsMobile'

// The counts beside the sidebar entries are the server's answer, not a local tally, so
// they cannot claim a provider is live when the site says otherwise.
const connectedCount = paymentIntegrations.connectedCount
const shippingConnected = shippingIntegrations.connectedCount

const pluginTabs = pluginSettingsTabs()

// On a phone the dialog is a full-screen list of sections, then one section at a time.
const isMobile = useIsMobile()
const tab = computed({
  get: () => (isMobile.value ? settings.pickedTab : settings.tab),
  set: (value) => (settings.tab = value),
})

const isCloudOverlayOpen = ref(false)

// Cloud has its own layer stack; ignoring its close preserves its menu event handling.
function setOpen(isOpen) {
  if (!isOpen && isCloudOverlayOpen.value) return
  settings.open = isOpen
}

function goBack() {
  if (settings.pickedTab) settings.tab = ''
  else settings.open = false
}

// These load when the dialog opens, not when their tab is shown: an unread registry counts
// zero, which reads as "nothing is connected", and an unread webhook list hides a failing one.
watch(
  () => settings.open,
  (isOpen) => {
    if (!isOpen) return
    paymentIntegrations.loadOnce()
    shippingIntegrations.loadOnce()
    pickupLocations.loadOnce()
    webhookStore.loadOnce()
    marketStore.loadOnce()
  },
  { immediate: true },
)
</script>

<template>
  <!-- Reka defaults teleported tabs to ltr; provide direction for layout and keyboard navigation. -->
  <ConfigProvider :dir="direction">
    <SettingsDialog
      :open="settings.open"
      v-model:tab="tab"
      :unmount-on-hide="false"
      @update:open="setOpen"
    >
      <template #title>{{ __('Commera settings') }}</template>

      <header class="flex h-12 shrink-0 items-center gap-1 border-b border-outline-gray-1 px-2 sm:hidden">
        <Button
          variant="ghost"
          size="lg"
          icon="lucide-chevron-left"
          class="rtl:-scale-x-100"
          :aria-label="settings.pickedTab ? __('Back') : __('Close')"
          @click="goBack"
        />
        <h2 aria-hidden="true" class="text-lg-semibold text-ink-gray-8">{{ __('Settings') }}</h2>
      </header>

      <SettingsSidebar
        class="sm:rtl:border-r-0 sm:rtl:border-l max-sm:max-h-none max-sm:flex-1 max-sm:border-b-0 max-sm:[&_[role=tab]]:h-10"
        :class="{ 'max-sm:hidden': settings.pickedTab }"
      >
        <SettingsNavGroup>
          <SettingsNavItem value="general">
            <template #prefix><span class="lucide-store size-4" aria-hidden="true" /></template>
            {{ __('General') }}
          </SettingsNavItem>
          <SettingsNavItem value="appearance">
            <template #prefix><span class="lucide-sun-moon size-4" aria-hidden="true" /></template>
            {{ __('Appearance') }}
          </SettingsNavItem>
          <SettingsNavItem value="emails">
            <template #prefix><span class="lucide-mail size-4" aria-hidden="true" /></template>
            {{ __('Emails') }}
          </SettingsNavItem>
          <SettingsNavItem value="languages">
            <template #prefix><span class="lucide-languages size-4" aria-hidden="true" /></template>
            {{ __('Languages') }}
          </SettingsNavItem>
          <SettingsNavItem value="markets">
            <template #prefix><span class="lucide-globe size-4" aria-hidden="true" /></template>
            {{ __('Markets') }}
            <template v-if="marketStore.markets.value" #suffix>
              <span class="text-sm text-ink-gray-5 tabular-nums">{{ marketStore.enabledCount.value }}</span>
            </template>
          </SettingsNavItem>
          <SettingsNavItem value="taxes">
            <template #prefix><span class="lucide-percent size-4" aria-hidden="true" /></template>
            {{ __('Taxes') }}
          </SettingsNavItem>
        </SettingsNavGroup>

        <SettingsNavGroup :label="__('Checkout', null, 'Storefront checkout')">
          <SettingsNavItem value="payments">
            <template #prefix><span class="lucide-credit-card size-4" aria-hidden="true" /></template>
            {{ __('Payments') }}
            <template #suffix>
              <span class="text-sm text-ink-gray-5 tabular-nums">{{ connectedCount }}</span>
            </template>
          </SettingsNavItem>
          <SettingsNavItem value="shipping">
            <template #prefix><ShippingIcon class="size-4" /></template>
            {{ __('Shipping') }}
            <template #suffix>
              <span class="text-sm text-ink-gray-5 tabular-nums">{{ shippingConnected }}</span>
            </template>
          </SettingsNavItem>
          <SettingsNavItem value="locations">
            <template #prefix><span class="lucide-map-pin size-4" aria-hidden="true" /></template>
            {{ __('Pickup locations') }}
            <!-- Nothing while pickup is off: a count there would suggest shoppers can collect today. -->
            <template v-if="pickupLocations.pickupEnabled.value" #suffix>
              <span class="text-sm text-ink-gray-5 tabular-nums">{{ pickupLocations.activeCount.value }}</span>
            </template>
          </SettingsNavItem>
          <SettingsNavItem value="checkout">
            <template #prefix><span class="lucide-shopping-cart size-4" aria-hidden="true" /></template>
            {{ __('General') }}
          </SettingsNavItem>
          <SettingsNavItem value="b2b">
            <template #prefix><span class="lucide-building-2 size-4" aria-hidden="true" /></template>
            {{ __('Wholesale') }}
          </SettingsNavItem>
        </SettingsNavGroup>

        <SettingsNavGroup :label="__('Connections')">
          <SettingsNavItem value="apps">
            <template #prefix><span class="lucide-chart-line size-4" aria-hidden="true" /></template>
            {{ __('Analytics') }}
          </SettingsNavItem>
          <SettingsNavItem value="plugins">
            <template #prefix><span class="lucide-blocks size-4" aria-hidden="true" /></template>
            {{ __('Plugins') }}
          </SettingsNavItem>
          <SettingsNavItem value="webhooks">
            <template #prefix><span class="lucide-webhook size-4" aria-hidden="true" /></template>
            {{ __('Webhooks') }}
            <template v-if="webhookStore.hasFailingWebhook.value" #suffix>
              <span class="size-2 rounded-full bg-surface-red-7" role="img" :aria-label="__('A webhook is failing')" />
            </template>
          </SettingsNavItem>
          <SettingsNavItem value="advanced">
            <template #prefix><span class="lucide-sliders-horizontal size-4" aria-hidden="true" /></template>
            {{ __('Advanced') }}
          </SettingsNavItem>
        </SettingsNavGroup>

        <SettingsNavGroup v-if="isMcpSettingsAvailable" :label="__('AI agents')">
          <SettingsNavItem value="mcp">
            <template #prefix><span class="lucide-bot size-4" aria-hidden="true" /></template>
            {{ __('MCP') }}
          </SettingsNavItem>
        </SettingsNavGroup>

        <SettingsNavGroup v-if="isCloudBillingAvailable" :label="__('Frappe Cloud')">
          <SettingsNavItem value="billing">
            <template #prefix><span class="lucide-receipt size-4" aria-hidden="true" /></template>
            {{ __('Billing') }}
          </SettingsNavItem>
          <SettingsNavItem v-if="isCloudDomainsAvailable" value="domains">
            <template #prefix><span class="lucide-globe size-4" aria-hidden="true" /></template>
            {{ __('Domains') }}
          </SettingsNavItem>
        </SettingsNavGroup>

        <SettingsNavGroup v-if="pluginTabs.length" :label="__('Installed plugins')">
          <SettingsNavItem v-for="tab in pluginTabs" :key="tab.value" :value="tab.value">
            <template #prefix><Icon :name="tab.icon" class="size-4" /></template>
            {{ tab.label }}
          </SettingsNavItem>
        </SettingsNavGroup>
      </SettingsSidebar>

      <!-- min-w-0 on the column and every panel: frappe-ui gives them `flex-1` with no
           min-width, so below ~780px the right-hand controls are clipped clean off. -->
      <SettingsContent class="commera-settings min-w-0" :class="{ 'max-sm:hidden': !settings.pickedTab }">
        <SettingsPanel value="general" class="min-w-0">
          <GeneralSettings :active="settings.open && settings.tab === 'general'" />
        </SettingsPanel>

        <SettingsPanel value="emails" class="min-w-0">
          <CustomerEmailsSettings :active="settings.open && settings.tab === 'emails'" />
        </SettingsPanel>

        <SettingsPanel value="languages" class="min-w-0">
          <LanguagesSettings :active="settings.open && settings.tab === 'languages'" />
        </SettingsPanel>

        <SettingsPanel value="markets" class="min-w-0">
          <MarketsSettings :active="settings.open && settings.tab === 'markets'" />
        </SettingsPanel>

        <SettingsPanel value="taxes" class="min-w-0">
          <TaxSettings :active="settings.open && settings.tab === 'taxes'" />
        </SettingsPanel>

        <SettingsPanel value="locations" class="min-w-0">
          <LocationsSettings :active="settings.open && settings.tab === 'locations'" />
        </SettingsPanel>

        <SettingsPanel value="checkout" class="min-w-0">
          <CheckoutSettings :active="settings.open && settings.tab === 'checkout'" />
        </SettingsPanel>

        <SettingsPanel value="b2b" class="min-w-0">
          <B2BSettings :active="settings.open && settings.tab === 'b2b'" />
        </SettingsPanel>

        <SettingsPanel value="appearance" class="min-w-0">
          <!-- The blank line keeps this tab's header level with the others. -->
          <SettingsPanelHeader>
            <div class="flex min-w-0 flex-col gap-1">
              <h2 class="text-lg font-semibold text-ink-gray-8">{{ __('Appearance') }}</h2>
              <p class="text-base" aria-hidden="true">&nbsp;</p>
            </div>
          </SettingsPanelHeader>
          <SettingsBody v-scroll-fade>
            <AppearancePicker />
          </SettingsBody>
        </SettingsPanel>

        <SettingsPanel value="payments" class="min-w-0">
          <IntegrationTabPanel
            :store="paymentIntegrations"
            :active="settings.tab === 'payments'"
            :title="__('Payments')"
          >
            <CashOnDeliverySettings :active="settings.open && settings.tab === 'payments'" />
          </IntegrationTabPanel>
        </SettingsPanel>

        <SettingsPanel value="shipping" class="min-w-0">
          <ShippingSections :active="settings.open && settings.tab === 'shipping'" />
        </SettingsPanel>

        <SettingsPanel value="apps" class="min-w-0">
          <AppsSettings :active="settings.open && settings.tab === 'apps'" />
        </SettingsPanel>

        <SettingsPanel value="plugins" class="min-w-0">
          <PluginsSettings :active="settings.open && settings.tab === 'plugins'" />
        </SettingsPanel>

        <SettingsPanel v-for="tab in pluginTabs" :key="tab.value" :value="tab.value" class="min-w-0">
          <PluginSettingsPanel :entry="tab.entry" :active="settings.open && settings.tab === tab.value" />
        </SettingsPanel>

        <SettingsPanel value="webhooks" class="min-w-0">
          <WebhooksSettings :active="settings.open && settings.tab === 'webhooks'" />
        </SettingsPanel>

        <SettingsPanel value="advanced" class="min-w-0">
          <AdvancedSettings :active="settings.open && settings.tab === 'advanced'" />
        </SettingsPanel>

        <SettingsPanel v-if="isMcpSettingsAvailable" value="mcp" class="min-w-0">
          <AiAgentsSettings :active="settings.open && settings.tab === 'mcp'" />
        </SettingsPanel>

        <!-- Unmount Cloud on close so it refreshes billing and domain state on return. -->
        <SettingsPanel v-if="isCloudBillingAvailable" value="billing" class="min-w-0">
          <CloudSettingsPanel
            v-if="settings.open && tab === 'billing'"
            v-model:overlay-open="isCloudOverlayOpen"
            panel="billing"
            :on-close="refreshBilling"
          />
        </SettingsPanel>
        <SettingsPanel v-if="isCloudDomainsAvailable" value="domains" class="min-w-0">
          <CloudSettingsPanel
            v-if="settings.open && tab === 'domains'"
            v-model:overlay-open="isCloudOverlayOpen"
            panel="domains"
            :on-close="refreshDomains"
          />
        </SettingsPanel>
      </SettingsContent>
    </SettingsDialog>
  </ConfigProvider>
</template>

<style>
/* The mobile dialog needs viewport height and no desktop gutters or panel insets. */
@media (max-width: 639.98px) {
  .dialog-scroll-container > div:has(.commera-settings) {
    min-height: 100dvh;
    justify-content: flex-start;
    padding: 0;
  }

  .dialog-content:has(.commera-settings) {
    margin: 0;
    border-radius: 0;
  }

  /* frappe-ui's SettingsRow is always side by side; a row with a full-size control stacks,
     like buzz's settings, so the label keeps the width. */
  .commera-settings .gap-8.py-3\.5:has(.sm\:w-72, .sm\:w-40) {
    flex-direction: column;
    align-items: stretch;
    gap: 0.5rem;
  }

  /* SettingsHeader's actions never shrink, so three of them crush the title; wrap them under it. */
  .commera-settings .items-start.justify-between.gap-4 {
    flex-wrap: wrap;
  }

  .commera-settings .items-start.justify-between.gap-4 > .min-w-0.flex-col {
    flex: 1 1 12rem;
  }

  .commera-settings .items-start.justify-between.gap-4 > .shrink-0 {
    flex-wrap: wrap;
  }

  .commera-settings .px-\[4\.4rem\] {
    padding-inline: 1rem;
  }

  .commera-settings .px-\[4\.4rem\].pt-10 {
    padding-top: 1.25rem;
  }
}
</style>

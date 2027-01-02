<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Alert, Badge, Button, Select, SettingsBody, SettingsRow, Switch } from 'frappe-ui'
import IndiaGstSettings from './IndiaGstSettings.vue'
import SettingsConfigHeader from './SettingsConfigHeader.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import TaxRateForm from './TaxRateForm.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { exactMoney as money } from '../../data/format'
import { __ } from '../../data/translation'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'

const props = defineProps({
  // Opening the Taxes tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const settings = useAdminRead('taxes.get_tax_settings', { immediate: false, onSuccess: adoptSettings })
const saveAction = useAdminAction('taxes.save_tax_settings')
const { values, adopt, commit } = useSettingsAutosave(saveAction)

const data = ref(null)
const india = computed(() => data.value?.india)
const savingField = ref('')
// The price basis changes what every shopper pays, so it waits for a confirmation.
const pendingBasis = ref(null)
const priceSwitchRef = ref(null)
const isAddingRate = ref(false)
const addRateButton = ref(null)

function flatten(record) {
  return {
    taxes_enabled: Boolean(record.taxes_enabled),
    default_tax_template: record.default_tax_template ?? '',
    default_item_tax_template: record.default_item_tax_template ?? '',
    prices_include_tax: record.prices_include_tax ?? '',
    gst_status: record.india?.gst_status ?? '',
    gstin: record.india?.gstin ?? '',
    company_address: record.india?.company_address ?? '',
  }
}

function adoptSettings(record) {
  pendingBasis.value = null
  data.value = record
  adopt(flatten(record))
}

watch(
  () => props.active,
  (active) => {
    if (active && !data.value && !settings.loading) settings.reload()
  },
  { immediate: true },
)

function isSaving(fieldname) {
  return saveAction.loading && savingField.value === fieldname
}

async function save(fieldname, value, label) {
  savingField.value = fieldname
  try {
    return await commit(fieldname, value, label, adoptSettings)
  } finally {
    if (savingField.value === fieldname) savingField.value = ''
  }
}

async function closeRateForm() {
  isAddingRate.value = false
  await nextTick()
  addRateButton.value?.$el?.focus?.()
}

function onRateSaved(record) {
  adoptSettings(record)
  closeRateForm()
}

function openExternal(url) {
  if (url) window.open(url, '_blank', 'noopener')
}

const isRegional = computed(() => data.value?.status === 'regional')
const taxesActive = computed(() => isRegional.value || Boolean(values.value.taxes_enabled))

const statusText = computed(() => {
  const status = data.value?.status
  if (status === 'regional') return __('Based on the delivery state.')
  if (status === 'store_rate') return __('Used for orders in your main market.')
  if (status === 'erp_rules') {
    return __('Tax Rules or market templates decide unless set here.')
  }
  return __('Used for orders in your main market.')
})

const rateOptions = computed(() => [
  { label: __('None'), value: '' },
  ...(data.value?.tax_rate_options ?? []).map((row) => ({ label: row.label, value: row.value })),
])

const itemRateOptions = computed(() => [
  { label: __('None'), value: '' },
  ...(data.value?.item_tax_template_options ?? []).map((row) => ({ label: row.label, value: row.value })),
])

function includesTax(basis) {
  return basis === 'Yes' || (basis === '' && Boolean(data.value?.templates_include_tax))
}

const savedPricesIncludeTax = computed(() => includesTax(values.value.prices_include_tax))

const basisAlertTitle = computed(() =>
  pendingBasis.value === 'Yes' ? __('Shoppers will pay less') : __('Shoppers will pay more'),
)

const basisConfirmLabel = computed(() =>
  pendingBasis.value === 'Yes' ? __('Include tax in prices') : __('Add tax at checkout'),
)

const basisPreview = computed(() => {
  if (!data.value?.can_set_price_basis) return __('Each tax template will determine how prices include tax.')
  const preview = data.value?.price_basis_preview
  if (!preview || pendingBasis.value === null) return ''
  const rate = `${preview.rate}%`
  if (includesTax(pendingBasis.value)) {
    return __('Now a {0} product costs shoppers {1}. After this change it costs {0}, with {2} tax inside at {3}.', [
      money(preview.price),
      money(preview.added.total),
      money(preview.included.tax),
      rate,
    ])
  }
  return __('Now a {0} product costs shoppers {0}. After this change it costs {1}, with {2} tax added at {3}.', [
    money(preview.price),
    money(preview.added.total),
    money(preview.added.tax),
    rate,
  ])
})

function askBasis(checked) {
  const next = checked ? 'Yes' : 'No'
  pendingBasis.value = savedPricesIncludeTax.value === checked ? null : next
}

async function cancelBasis() {
  pendingBasis.value = null
  await nextTick()
  priceSwitchRef.value?.$el?.focus?.()
}

async function confirmBasis() {
  const value = pendingBasis.value
  const saved = await save('prices_include_tax', value, __('All prices include tax'))
  if (saved) pendingBasis.value = null
}
</script>

<template>
  <template v-if="isAddingRate && data.needs_india_compliance">
    <SettingsConfigHeader :title="__('Add tax rate')" @back="closeRateForm" />
    <SettingsBody v-scroll-fade>
      <EmptyState
        compact
        icon="lucide-percent"
        :title="__('GST rates come from India Compliance, which splits GST by delivery state.')"
      >
        <Button
          variant="solid"
          theme="gray"
          icon-right="lucide-arrow-up-right"
          :label="data.india_compliance_installed ? __('Open India Compliance') : __('Get India Compliance')"
          @click="openExternal(data.erp_links.india_compliance)"
        />
      </EmptyState>
    </SettingsBody>
  </template>

  <TaxRateForm v-else-if="isAddingRate" @back="closeRateForm" @saved="onRateSaved" />

  <template v-else>
    <SettingsPanelHeader
      :title="__('Taxes')"
      :description="__('Manage tax rates and pricing.')"
    >
      <template #actions>
        <Button
          v-if="data"
          ref="addRateButton"
          class="shrink-0"
          variant="solid"
          theme="gray"
          icon-left="lucide-plus"
          :label="__('Add tax rate')"
          @click="isAddingRate = true"
        />
      </template>
    </SettingsPanelHeader>

    <SettingsBody v-scroll-fade>
      <EmptyState
        v-if="settings.error && !data"
        compact
        icon="lucide-triangle-alert"
        :title="__('This could not be loaded')"
        :description="__('Your tax settings are unchanged.')"
      >
        <Button :label="__('Try again')" variant="subtle" theme="gray" @click="settings.reload()" />
      </EmptyState>

      <SettingsSkeleton v-else-if="!data" :rows="4" />

      <div v-else>
        <div class="divide-y divide-outline-gray-1">
          <SettingsRow
            v-if="!isRegional"
            :title="__('Enable taxes')"
            :description="
              data.status === 'erp_rules' && !values.taxes_enabled
                ? __('Off for the store rate, but ERPNext Tax Rules or market templates still charge tax.')
                : __('Charge tax on store orders and set a default tax for new products.')
            "
          >
            <Switch
              size="sm"
              :model-value="Boolean(values.taxes_enabled)"
              :disabled="isSaving('taxes_enabled')"
              @update:model-value="save('taxes_enabled', $event ? 1 : 0, __('Taxes'))"
            />
          </SettingsRow>

          <template v-if="taxesActive">
            <SettingsRow :title="__('Store tax rate')" :description="statusText">
              <div v-if="isRegional" class="flex w-full sm:w-72">
                <Badge variant="subtle" theme="gray" size="md" :label="__('Automatic · India GST')" />
              </div>
              <Select
                v-else-if="data.tax_rate_options.length"
                class="w-full sm:w-72 max-sm:h-10"
                :model-value="values.default_tax_template"
                :options="rateOptions"
                :disabled="isSaving('default_tax_template')"
                @update:model-value="save('default_tax_template', $event ?? '', __('Store tax rate'))"
              />
              <span v-else class="w-full text-base text-ink-gray-6 sm:w-72">
                {{ __('No tax rates yet. Use Add tax rate above to create one.') }}
              </span>
            </SettingsRow>

            <SettingsRow :title="__('Default product tax')" :description="__('Applied to new products.')">
              <Select
                v-if="data.item_tax_template_options.length"
                class="w-full sm:w-72 max-sm:h-10"
                :model-value="values.default_item_tax_template"
                :options="itemRateOptions"
                :disabled="isSaving('default_item_tax_template')"
                @update:model-value="save('default_item_tax_template', $event ?? '', __('Default product tax'))"
              />
              <span v-else class="w-full text-base text-ink-gray-6 sm:w-72">
                {{ __('No product tax templates yet.') }}
              </span>
            </SettingsRow>

            <div v-if="data.status !== 'off' || values.prices_include_tax">
              <SettingsRow
                :title="__('All prices include tax')"
                :description="
                  data.can_set_price_basis
                    ? __('Include tax in product prices instead of adding it at checkout.')
                    : __('Set a tax rate without fixed amounts to choose this.')
                "
              >
                <Switch
                  ref="priceSwitchRef"
                  size="sm"
                  :model-value="savedPricesIncludeTax"
                  :disabled="!data.can_set_price_basis || isSaving('prices_include_tax')"
                  @update:model-value="askBasis($event)"
                />
              </SettingsRow>
              <Transition
                enter-active-class="transition duration-150 ease-out motion-reduce:transition-none"
                enter-from-class="opacity-0 -translate-y-1"
                leave-active-class="transition duration-100 ease-out motion-reduce:transition-none"
                leave-to-class="opacity-0 -translate-y-1"
              >
                <div v-if="pendingBasis !== null" class="pb-3.5">
                  <Alert
                    theme="amber"
                    :title="basisAlertTitle"
                    :description="basisPreview"
                    :primary-action="{
                      label: basisConfirmLabel,
                      loading: isSaving('prices_include_tax'),
                      onClick: confirmBasis,
                    }"
                    :secondary-action="{
                      label: __('Cancel'),
                      disabled: isSaving('prices_include_tax'),
                      onClick: cancelBasis,
                    }"
                  />
                </div>
              </Transition>
            </div>
          </template>
        </div>

        <IndiaGstSettings
          v-if="india"
          :india="india"
          :values="values"
          :gst-templates="data.gst_templates"
          :company-abbr="data.company_abbr"
          :is-saving="isSaving"
          :save="save"
          :save-action="saveAction"
          :adopt-settings="adoptSettings"
          :open-external="openExternal"
          @saving-field="savingField = $event"
          @update:gst-status="values.gst_status = $event"
        />

        <div v-if="data.erp_links?.manage_taxes" class="border-t border-outline-gray-1">
          <SettingsRow :title="__('Tax setup')" :description="__('Manage tax templates, rules, and accounts.')">
            <Button
              class="max-sm:h-10"
              variant="subtle"
              theme="gray"
              icon-right="lucide-arrow-up-right"
              :label="__('Manage taxes')"
              @click="openExternal(data.erp_links.manage_taxes)"
            />
          </SettingsRow>
        </div>
      </div>
    </SettingsBody>
  </template>
</template>

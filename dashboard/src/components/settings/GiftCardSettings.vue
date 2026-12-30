<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Select, SettingsBody, SettingsRow, Switch, TextInput } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { symbolFor } from '../../data/format'
import {
  EXPIRY_POLICY_OPTIONS,
  EXPIRY_UNIT_OPTIONS,
  formatOptionalLimit,
  parseOptionalLimit,
} from '../../data/giftCards'
import { __ } from '../../data/translation'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'

const props = defineProps({
  // Opening the tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const FIELD_NAMES = [
  'enabled',
  'liability_account',
  'promotional_expense_account',
  'breakage_income_account',
  'tax_exempt_item_tax_template',
  'default_expiry_policy',
  'default_expiry_value',
  'default_expiry_unit',
  'max_issue_amount',
  'max_cards_per_order',
  'allow_gift_card_purchase_with_gift_card',
  'allow_targeted_discounts_on_gift_cards',
  'post_gl_on_manual_issue',
  'enable_public_balance_checker',
]

function extractFields(payload) {
  const fields = {}
  for (const field of FIELD_NAMES) {
    if (field in (payload ?? {})) fields[field] = payload[field]
  }
  return fields
}

const settings = useAdminRead('gift_cards.get_gift_card_settings', { immediate: false })
const save = useAdminAction('gift_cards.save_gift_card_settings')
const { values, adopt, set, commit } = useSettingsAutosave(save, { preserveEdits: true })

const options = ref({
  liability_accounts: [],
  expense_accounts: [],
  income_accounts: [],
  item_tax_templates: [],
})
const storeCurrency = ref('')
const savingFields = ref(new Set())
const accountingOpen = ref(false)

function syncPayload(payload) {
  if (!payload) return
  adopt(extractFields(payload))
  if (payload.options) options.value = payload.options
  if (payload.currency) storeCurrency.value = payload.currency
}

watch(() => settings.data, syncPayload, { immediate: true })

watch(
  () => props.active,
  (isActive) => {
    if (isActive && !settings.isFinished) settings.reload()
  },
  { immediate: true },
)

const enabled = computed(() => Boolean(values.value.enabled))
const usesDurationExpiry = computed(() => values.value.default_expiry_policy === 'After Duration')
const maxIssueAmountDisplay = computed(() => formatOptionalLimit(values.value.max_issue_amount))
const currencySymbol = computed(() => symbolFor(storeCurrency.value))
const isSaving = (field) => savingFields.value.has(field)

function withSelected(list, selectedValue) {
  const items = list ?? []
  if (!selectedValue || items.some((item) => item.value === selectedValue)) return items
  return [{ label: selectedValue, value: selectedValue }, ...items]
}

const liabilityAccountOptions = computed(() =>
  withSelected(options.value.liability_accounts, values.value.liability_account),
)
const expenseAccountOptions = computed(() =>
  withSelected(options.value.expense_accounts, values.value.promotional_expense_account),
)
const incomeAccountOptions = computed(() =>
  withSelected(options.value.income_accounts, values.value.breakage_income_account),
)
const taxTemplateOptions = computed(() =>
  withSelected(options.value.item_tax_templates, values.value.tax_exempt_item_tax_template),
)

async function commitField(field, value, label) {
  savingFields.value = new Set([...savingFields.value, field])
  try {
    await commit(field, value, label, (saved) => {
      if (saved) syncPayload(saved)
    })
  } finally {
    const next = new Set(savingFields.value)
    next.delete(field)
    savingFields.value = next
  }
}

async function commitMaxIssueAmount() {
  const next = parseOptionalLimit(values.value.max_issue_amount)
  if (next === 0) set('max_issue_amount', 0)
  await commitField('max_issue_amount', next, __('Maximum manual issue amount'))
}
</script>

<template>
  <SettingsPanelHeader>
    <div class="flex min-w-0 flex-col gap-1">
      <h2 class="text-xl font-semibold text-ink-gray-9">{{ __('Gift cards') }}</h2>
      <p class="text-base text-ink-gray-6">
        {{ __('Configure expiration rules, limits, storefront policies, and ERPNext accounting.') }}
      </p>
    </div>
  </SettingsPanelHeader>

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="settings.error"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
      :description="__('Try again to check your gift card settings.')"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="settings.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="settings.loading && !settings.data" :rows="5" />

    <div v-else class="divide-y divide-outline-gray-1">
      <SettingsRow
        :title="__('Enable gift cards')"
        :description="__('Allow selling, issuing, and redeeming digital gift cards, and set up default liability accounts automatically. Turning this off blocks redemptions and hides the storefront balance checker.')"
      >
        <Switch
          size="sm"
          :aria-label="__('Enable gift cards')"
          :model-value="enabled"
          :disabled="isSaving('enabled')"
          @update:model-value="commitField('enabled', $event ? 1 : 0, __('Gift cards'))"
        />
      </SettingsRow>

      <div class="divide-y divide-outline-gray-1 pt-5">
        <div class="pb-2 pt-2">
          <h3 class="text-base font-semibold text-ink-gray-9">{{ __('Expiration and limits') }}</h3>
          <p class="mt-1 text-sm text-ink-gray-6">
            {{ __('Default expiration schedule and guardrails for issuance and checkout.') }}
          </p>
        </div>

        <SettingsRow
          :title="__('Default expiration policy')"
          :description="__('Applied when a gift card product or manual issuance does not specify an expiration date.')"
        >
          <Select
            class="w-full sm:w-56 max-sm:h-10"
            :model-value="values.default_expiry_policy || 'Never'"
            :options="EXPIRY_POLICY_OPTIONS"
            :disabled="isSaving('default_expiry_policy')"
            @update:model-value="commitField('default_expiry_policy', $event, __('Default expiration policy'))"
          />
        </SettingsRow>

        <SettingsRow
          v-if="usesDurationExpiry"
          :title="__('Default expiration duration')"
          :description="__('Length of time from issuance before a gift card expires.')"
        >
          <div class="flex w-full items-center gap-2 sm:w-56">
            <TextInput
              class="w-24 max-sm:h-10 max-sm:[&_input]:h-10"
              type="number"
              inputmode="numeric"
              min="1"
              :aria-label="__('Expiration duration value')"
              :model-value="values.default_expiry_value"
              :disabled="isSaving('default_expiry_value')"
              @update:model-value="set('default_expiry_value', $event)"
              @blur="commitField('default_expiry_value', Number(values.default_expiry_value || 0), __('Default expiration duration'))"
            />
            <Select
              class="min-w-0 flex-1 max-sm:h-10"
              :aria-label="__('Expiration duration unit')"
              :model-value="values.default_expiry_unit || 'Months'"
              :options="EXPIRY_UNIT_OPTIONS"
              :disabled="isSaving('default_expiry_unit')"
              @update:model-value="commitField('default_expiry_unit', $event, __('Default expiration unit'))"
            />
          </div>
        </SettingsRow>

        <SettingsRow
          :title="__('Maximum manual issue amount')"
          :description="__('Cap on a single manually issued gift card. Leave blank for no limit.')"
        >
          <TextInput
            class="w-full sm:w-56 max-sm:h-10 max-sm:[&_input]:h-10"
            type="number"
            inputmode="decimal"
            min="0"
            step="0.01"
            :placeholder="__('No limit')"
            :aria-label="__('Maximum manual issue amount')"
            :model-value="maxIssueAmountDisplay"
            :disabled="isSaving('max_issue_amount')"
            @update:model-value="set('max_issue_amount', $event)"
            @blur="commitMaxIssueAmount"
          >
            <template v-if="currencySymbol" #prefix>
              <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
            </template>
          </TextInput>
        </SettingsRow>

        <SettingsRow
          :title="__('Maximum cards per order')"
          :description="__('Maximum number of gift cards a shopper can redeem on a single order.')"
        >
          <TextInput
            class="w-full sm:w-56 max-sm:h-10 max-sm:[&_input]:h-10"
            type="number"
            inputmode="numeric"
            min="1"
            :aria-label="__('Maximum cards per order')"
            :model-value="values.max_cards_per_order"
            :disabled="isSaving('max_cards_per_order')"
            @update:model-value="set('max_cards_per_order', $event)"
            @blur="commitField('max_cards_per_order', Number(values.max_cards_per_order || 1), __('Maximum cards per order'))"
          />
        </SettingsRow>
      </div>

      <div class="divide-y divide-outline-gray-1 pt-5">
        <div class="pb-2 pt-2">
          <h3 class="text-base font-semibold text-ink-gray-9">{{ __('Storefront policies') }}</h3>
          <p class="mt-1 text-sm text-ink-gray-6">
            {{ __('Control how gift cards behave at checkout, in promotions, and on manual issuance.') }}
          </p>
        </div>

        <SettingsRow
          :title="__('Allow buying gift cards with gift cards')"
          :description="__('Off by default to prevent recycling gift card balances into new gift cards.')"
        >
          <Switch
            size="sm"
            :aria-label="__('Allow buying gift cards with gift cards')"
            :model-value="Boolean(values.allow_gift_card_purchase_with_gift_card)"
            :disabled="isSaving('allow_gift_card_purchase_with_gift_card')"
            @update:model-value="commitField('allow_gift_card_purchase_with_gift_card', $event ? 1 : 0, __('Gift card purchase policy'))"
          />
        </SettingsRow>

        <SettingsRow
          :title="__('Allow targeted discounts on gift cards')"
          :description="__('Permit discounts that explicitly target a gift card product. Store-wide discounts remain excluded.')"
        >
          <Switch
            size="sm"
            :aria-label="__('Allow targeted discounts on gift cards')"
            :model-value="Boolean(values.allow_targeted_discounts_on_gift_cards)"
            :disabled="isSaving('allow_targeted_discounts_on_gift_cards')"
            @update:model-value="commitField('allow_targeted_discounts_on_gift_cards', $event ? 1 : 0, __('Targeted discount policy'))"
          />
        </SettingsRow>

        <SettingsRow
          :title="__('Post journal entries on manual issue and adjustments')"
          :description="__('Automatically post accounting entries for manually issued cards, balance adjustments, and automation-issued cards, and use this as the default for bulk batches.')"
        >
          <Switch
            size="sm"
            :aria-label="__('Post journal entries on manual issue and adjustments')"
            :model-value="Boolean(values.post_gl_on_manual_issue)"
            :disabled="isSaving('post_gl_on_manual_issue')"
            @update:model-value="commitField('post_gl_on_manual_issue', $event ? 1 : 0, __('Manual issue accounting'))"
          />
        </SettingsRow>

        <SettingsRow
          :title="__('Enable public balance checker')"
          :description="__('Let anyone with a gift card code check its remaining balance and expiry date without signing in.')"
        >
          <Switch
            size="sm"
            :aria-label="__('Enable public balance checker')"
            :model-value="Boolean(values.enable_public_balance_checker)"
            :disabled="isSaving('enable_public_balance_checker')"
            @update:model-value="commitField('enable_public_balance_checker', $event ? 1 : 0, __('Public balance checker'))"
          />
        </SettingsRow>
      </div>

      <div class="pt-5">
        <button
          type="button"
          class="group flex w-full items-center justify-between gap-3 py-2 text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
          aria-controls="gift-card-accounting-panel"
          :aria-expanded="accountingOpen"
          @click="accountingOpen = !accountingOpen"
        >
          <div class="min-w-0 flex-1">
            <h3 class="text-base font-semibold text-ink-gray-9 transition-colors duration-150 group-hover:text-ink-gray-8">
              {{ __('ERPNext accounting') }}
            </h3>
            <p class="mt-1 text-sm text-ink-gray-6">
              {{ __('Accounts used for deferred gift card liability, promotional issuance, breakage income, and tax-exempt gift card sales.') }}
            </p>
          </div>
          <span
            :class="[
              'lucide-chevron-down size-4 shrink-0 text-ink-gray-5 transition-transform duration-200 ease-out motion-reduce:transition-none',
              accountingOpen && 'rotate-180',
            ]"
            aria-hidden="true"
          />
        </button>

        <div
          id="gift-card-accounting-panel"
          class="grid grid-cols-[minmax(0,1fr)] transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none"
          :class="accountingOpen ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'"
        >
          <div class="min-w-0 overflow-hidden divide-y divide-outline-gray-1" :inert="!accountingOpen || undefined">
            <SettingsRow
              :title="__('Liability account')"
              :description="__('Credited on sale, debited on redemption.')"
            >
              <Select
                class="w-full sm:w-72 max-sm:h-10"
                :model-value="values.liability_account || ''"
                :options="liabilityAccountOptions"
                :placeholder="__('Select liability account')"
                :disabled="isSaving('liability_account')"
                @update:model-value="commitField('liability_account', $event || '', __('Liability account'))"
              />
            </SettingsRow>

            <SettingsRow
              :title="__('Promotional expense account')"
              :description="__('Debited on complimentary issuance and promos.')"
            >
              <Select
                class="w-full sm:w-72 max-sm:h-10"
                :model-value="values.promotional_expense_account || ''"
                :options="expenseAccountOptions"
                :placeholder="__('Select expense account')"
                :disabled="isSaving('promotional_expense_account')"
                @update:model-value="commitField('promotional_expense_account', $event || '', __('Promotional expense account'))"
              />
            </SettingsRow>

            <SettingsRow
              :title="__('Breakage income account')"
              :description="__('Credited when expired or disabled balances close.')"
            >
              <Select
                class="w-full sm:w-72 max-sm:h-10"
                :model-value="values.breakage_income_account || ''"
                :options="incomeAccountOptions"
                :placeholder="__('Select income account')"
                :disabled="isSaving('breakage_income_account')"
                @update:model-value="commitField('breakage_income_account', $event || '', __('Breakage income account'))"
              />
            </SettingsRow>

            <SettingsRow
              :title="__('Tax-exempt item tax template')"
              :description="__('0% tax template applied to gift card sales.')"
            >
              <Select
                class="w-full sm:w-72 max-sm:h-10"
                :model-value="values.tax_exempt_item_tax_template || ''"
                :options="taxTemplateOptions"
                :placeholder="__('Select tax template')"
                :disabled="isSaving('tax_exempt_item_tax_template')"
                @update:model-value="commitField('tax_exempt_item_tax_template', $event || '', __('Tax-exempt item tax template'))"
              />
            </SettingsRow>
          </div>
        </div>
      </div>
    </div>
  </SettingsBody>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Select, SettingsBody, SettingsRow, Skeleton } from 'frappe-ui'
import StoreField from './StoreField.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsLinkControl from './SettingsLinkControl.vue'
import EmptyState from '../EmptyState.vue'
import SkeletonText from '../SkeletonText.vue'
import { useAdminAction, useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { storeCategory } from '../../data/boot'
import { CATEGORIES } from '../../ia/onboarding'
import { __ } from '../../data/translation'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'

const props = defineProps({
  // Opening the dialog should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const STORE_FIELDS = ['store_name', 'contact_email', 'contact_phone', 'working_hours', 'company', 'store_category']

const COMPANY_FIELD = { options: 'Company' }

const store = useAdminRead('settings.get_store_settings', { immediate: false, quiet: true })
const company = useAdminRead('settings.get_company_profile', { immediate: false, quiet: true })
const save = useAdminAction('settings.save_store_settings', { quiet: true })

const { values, stored, adopt, commit, set } = useSettingsAutosave(save, { preserveEdits: true })
const feedback = ref({})

function editField(field, value) {
  set(field, value)
  delete feedback.value[field]
}

function revert(field) {
  set(field, stored.value[field])
  delete feedback.value[field]
}

const storeLoading = computed(() => store.loading && !store.data)

function pickStoreFields(record) {
  return Object.fromEntries(STORE_FIELDS.map((fieldname) => [fieldname, record[fieldname]]))
}

watch(
  () => store.data,
  (data) => data && adopt(pickStoreFields(data)),
  { immediate: true },
)

watch(
  () => props.active,
  (isActive) => {
    if (!isActive) return
    if (!store.isFinished) store.reload()
    if (!company.isFinished) company.reload()
  },
  { immediate: true },
)

// The save answers with the branding fields too; only the ones this screen owns are adopted.
function commitStoreField(fieldname, event, label) {
  const { value, validity, validationMessage } = event.target
  if (!validity.valid) {
    set(fieldname, value)
    feedback.value[fieldname] = {
      error:
        fieldname === 'contact_email'
          ? __('Enter a valid email address. This change is unsaved.')
          : validationMessage || __('Check this value. This change is unsaved.'),
    }
    return
  }
  feedback.value[fieldname] = { status: __('Saving…') }
  const saving = feedback.value[fieldname]
  commit(fieldname, value, label, null, (error) => {
    feedback.value[fieldname] = error
      ? { error: errorMessage(error, __('Could not save. Adjust the value or revert.')) }
      : { status: __('Saved') }
  }).then(() => {
    if (feedback.value[fieldname] === saving) delete feedback.value[fieldname]
  })
}

function commitStoreCategory(value) {
  commit('store_category', value, __('Store category'), (saved) => {
    adopt(pickStoreFields(saved))
    storeCategory.value = saved.store_category
  })
}

function commitCompany(value) {
  commit('company', value, __('Business'), (saved) => {
    adopt(pickStoreFields(saved))
    return company.reload()
  })
}

// This site's own Desk, on this site's own origin — the dashboard and the books are one install.
const companyLink = computed(() =>
  company.data ? `/app/company/${encodeURIComponent(company.data.name)}` : '',
)
</script>

<template>
  <SettingsPanelHeader
    :title="__('General')"
    :description="__('How your storefront names itself, and how customers reach you.')"
  />

  <SettingsBody v-scroll-fade>
    <!-- Titles render at once and only inputs wait: a generic skeleton shrank the panel 20px when the
         phone row arrived. A failed read shows no blank inputs that would save over stored values. -->
    <EmptyState
      v-if="store.error && !store.data"
      compact
      icon="lucide-triangle-alert"
      :title="__('Store details could not be loaded')"
      :description="errorMessage(store.error)"
    >
      <Button :label="__('Try again')" :loading="store.loading" @click="store.reload()" />
    </EmptyState>
    <div v-else class="divide-y divide-outline-gray-1">
      <SettingsRow :title="__('Store name')" :description="__('Shown across your storefront and in the browser tab.')">
        <Skeleton v-if="storeLoading" class="h-7 w-full rounded-4 sm:w-72" />
        <StoreField
          v-else
          :label="__('Store name')"
          field="store_name"
          :value="values.store_name"
          :feedback="feedback.store_name"
          @edit="editField('store_name', $event)"
          @commit="commitStoreField('store_name', $event, __('Store name'))"
          @revert="revert('store_name')"
        />
      </SettingsRow>
      <SettingsRow :title="__('Contact email')" :description="__('Where customers reach you, and who order mail comes from.')">
        <Skeleton v-if="storeLoading" class="h-7 w-full rounded-4 sm:w-72" />
        <StoreField
          v-else
          :label="__('Contact email')"
          field="contact_email"
          :value="values.contact_email"
          :feedback="feedback.contact_email"
          @edit="editField('contact_email', $event)"
          @commit="commitStoreField('contact_email', $event, __('Contact email'))"
          @revert="revert('contact_email')"
        />
      </SettingsRow>
      <SettingsRow :title="__('Store category')">
        <Skeleton v-if="storeLoading" class="h-7 w-full rounded-4 sm:w-72" />
        <Select
          v-else
          :model-value="values.store_category"
          class="w-full sm:w-72"
          :options="CATEGORIES"
          :aria-label="__('Store category')"
          @update:model-value="commitStoreCategory"
        />
      </SettingsRow>
      <SettingsRow :title="__('Contact phone')">
        <Skeleton v-if="storeLoading" class="h-7 w-full rounded-4 sm:w-72" />
        <StoreField
          v-else
          :label="__('Contact phone')"
          field="contact_phone"
          :value="values.contact_phone"
          :feedback="feedback.contact_phone"
          @edit="editField('contact_phone', $event)"
          @commit="commitStoreField('contact_phone', $event, __('Contact phone'))"
          @revert="revert('contact_phone')"
        />
      </SettingsRow>
      <SettingsRow :title="__('Working hours')" :description="__('Shown alongside your contact details.')">
        <Skeleton v-if="storeLoading" class="h-7 w-full rounded-4 sm:w-72" />
        <StoreField
          v-else
          :label="__('Working hours')"
          field="working_hours"
          :value="values.working_hours"
          :feedback="feedback.working_hours"
          @edit="editField('working_hours', $event)"
          @commit="commitStoreField('working_hours', $event, __('Working hours'))"
          @revert="revert('working_hours')"
        />
      </SettingsRow>
    </div>

    <!-- The details are read-only on purpose: these are accounting facts, and changing them here
         would mean changing them in one place and not the other. Which company is picked is ours. -->
    <div class="mt-8 border-t border-outline-gray-1 pt-6">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h3 class="text-base font-medium text-ink-gray-8">{{ __('Business') }}</h3>
          <p class="mt-1 text-p-sm text-ink-gray-5">
            {{ __('The business your store sells as. Its details are edited on its own page.') }}
          </p>
        </div>
        <!-- Held in place, disabled, while the company loads: appearing late it narrowed the
             description beside it, which rewrapped and pushed the rows below down a line. -->
        <Button
          v-if="!company.isFinished || company.data"
          :disabled="!company.data"
          :label="__('Edit business details')"
          icon-right="lucide-external-link"
          :href="companyLink"
        />
      </div>

      <SettingsRow class="mt-2" :title="__('Sells as')">
        <SettingsLinkControl
          :field="COMPANY_FIELD"
          :disabled="!store.data"
          :model-value="values.company ?? ''"
          options-path="settings.get_link_options"
          required
          @update:model-value="commitCompany"
        />
      </SettingsRow>

      <!-- Gated on isFinished, not on data: an in-flight request has no data either, and saying
           there is no company while still asking for one states the opposite of the truth. -->
      <EmptyState
        v-if="company.error && !company.data"
        compact
        icon="lucide-triangle-alert"
        :title="__('Business details could not be loaded')"
        :description="errorMessage(company.error)"
      >
        <Button :label="__('Try again')" :loading="company.loading" @click="company.reload()" />
      </EmptyState>
      <EmptyState
        v-else-if="company.isFinished && store.data && !company.data"
        compact
        icon="lucide-building-2"
        :title="__('No business is set for this store yet')"
        :description="__('Pick one above and orders will be made out to it.')"
      />

      <!-- The same rows while loading, values skeletoned at their own line height, so the block is the
         size it will be. Five generic two-line rows stood 170px taller than these one-line ones. -->
      <div v-else class="mt-2 divide-y divide-outline-gray-1">
        <SettingsRow :title="__('Registered name')">
          <SkeletonText v-if="!company.data" class="w-40 text-base" />
          <p v-else class="text-base text-ink-gray-7">{{ company.data.name }}</p>
        </SettingsRow>
        <SettingsRow :title="__('Registered address')">
          <SkeletonText v-if="!company.data" class="w-48 text-p-base" />
          <p v-else class="max-w-xs whitespace-pre-line text-end text-p-base text-ink-gray-7">
            {{ company.data.address ?? __('No address set yet') }}
          </p>
        </SettingsRow>
        <SettingsRow :title="__('Currency')">
          <SkeletonText v-if="!company.data" class="w-24 text-base" />
          <p v-else class="text-base text-ink-gray-7">
            {{ company.data.currency }}<span v-if="company.data.country"> · {{ company.data.country }}</span>
          </p>
        </SettingsRow>
        <SettingsRow
          :title="__('Tax ID')"
          :description="__('Printed on invoices. Tax rates themselves are set by your books, not here.')"
        >
          <SkeletonText v-if="!company.data" class="w-12 text-base" />
          <p v-else class="text-base text-ink-gray-7 tabular-nums">
            {{ company.data.tax_id ?? __('Not set') }}
          </p>
        </SettingsRow>
        <SettingsRow :title="__('Financial year')">
          <SkeletonText v-if="!company.data" class="w-24 text-base" />
          <p v-else class="text-base text-ink-gray-7 tabular-nums">
            {{ company.data.fiscal_year ?? __('None covers today') }}
          </p>
        </SettingsRow>
      </div>
    </div>
  </SettingsBody>
</template>

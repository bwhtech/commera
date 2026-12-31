<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Alert, Button, SettingsBody, dayjs, toast } from 'frappe-ui'
import SettingsConfigHeader from './SettingsConfigHeader.vue'
import SettingsFieldRows from './SettingsFieldRows.vue'
import { wasAborted } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'

const props = defineProps({
  card: { type: Object, required: true },
  turningOn: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  // (slug, values) => { data, error }; null where the registry has no test route.
  testConnection: { type: Function, default: null },
})

const emit = defineEmits(['back', 'save'])

// A Password never arrives with its value — the server sends `is_set` and a null instead —
// so a secret starts blank and staying blank keeps whatever is stored.
const values = reactive(
  Object.fromEntries(
    props.card.groups.flatMap((group) =>
      group.fields.map((field) => [field.fieldname, field.is_secret ? '' : (field.value ?? '')]),
    ),
  ),
)

// Follows the switch as it is typed, so the banner never disagrees with the form.
const isTestMode = computed(() =>
  'test_mode' in values ? Boolean(Number(values.test_mode)) : Boolean(props.card.test_mode),
)
const canTest = computed(() => Boolean(props.testConnection && props.card.can_test_connection))
const testing = ref(false)
const testResult = ref(null)

// A result describes the values it tested, so any edit makes it stale.
watch(values, () => (testResult.value = null))

async function runTest() {
  testing.value = true
  const { data, error } = await props.testConnection(props.card.slug, { ...values })
  testing.value = false
  if (wasAborted(error)) return
  testResult.value = data
    ? { theme: 'green', title: data.message ?? __('Connected.'), description: data.note }
    : { theme: 'red', title: __('Could not connect.'), description: errorMessage(error) }
}

const lastCallback = computed(() =>
  props.card.last_callback_at
    ? __('Last callback from {0}: {1}', [props.card.label, dayjs(props.card.last_callback_at).fromNow()])
    : __('No callback from {0} yet.', [props.card.label]),
)

// The clipboard is refused outright over plain http and in some embedded browsers,
// so the URL is put in front of the merchant to copy by hand.
async function copyWebhookUrl() {
  try {
    await navigator.clipboard.writeText(props.card.webhook_url)
    toast.success(__('Webhook URL copied'))
  } catch {
    toast.error(__('Could not copy the webhook URL'), { description: props.card.webhook_url })
  }
}
</script>

<template>
  <SettingsConfigHeader :title="card.label" @back="emit('back')">
    <template #actions>
      <Button
        v-if="canTest"
        :label="__('Test connection')"
        :loading="testing"
        :loading-text="__('Testing…')"
        @click="runTest"
      />
      <Button
        :label="turningOn ? __('Save and turn on') : __('Save settings')"
        variant="solid"
        theme="gray"
        :loading="saving"
        @click="emit('save', values)"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <div v-if="testResult || (isTestMode && card.kind === 'payment') || card.readiness?.length" class="mb-4 space-y-2">
      <Alert
        v-if="testResult"
        :theme="testResult.theme"
        :title="testResult.title"
        :description="testResult.description"
      />
      <Alert
        v-if="isTestMode && card.kind === 'payment'"
        theme="blue"
        :title="__('Test mode is on.')"
        :description="__('Customers cannot pay with real money.')"
      />
      <Alert
        v-for="warning in card.readiness"
        :key="warning.title"
        theme="amber"
        :title="warning.title"
        :description="warning.description"
      />
    </div>

    <div class="divide-y divide-outline-gray-1">
      <!-- A Link here is a pickup Address or a currency: pickable, because a name typed from
           memory that does not match reads to the carrier as no origin at all. -->
      <SettingsFieldRows
        :groups="card.groups"
        :values="values"
        link-options-path="integrations.get_link_options"
        stacked
        @update="(fieldname, value) => (values[fieldname] = value)"
      />
    </div>

    <!-- The provider needs this URL in its own panel, and it is the one thing here that
         is read rather than written, so it gets a copy button and no input. -->
    <div v-if="card.webhook_url" class="mt-6 border-t border-outline-gray-1 pt-4">
      <p class="text-sm text-ink-gray-5">{{ __('Webhook URL') }}</p>
      <div class="mt-2 flex items-center gap-2">
        <code class="min-w-0 flex-1 truncate rounded bg-surface-gray-2 px-2 py-1 text-sm text-ink-gray-7">
          {{ card.webhook_url }}
        </code>
        <Button :label="__('Copy')" icon-left="lucide-copy" @click="copyWebhookUrl" />
      </div>
      <p class="mt-2 text-sm text-ink-gray-5">{{ __("Add this in {0}'s webhook settings.", [card.label]) }}</p>
    </div>

    <div v-if="card.logs_url" class="mt-6 border-t border-outline-gray-1 pt-4">
      <p class="text-sm text-ink-gray-5">{{ lastCallback }}</p>
      <Button
        class="mt-2"
        :label="__('View error logs')"
        icon-right="lucide-external-link"
        variant="ghost"
        :href="card.logs_url"
      />
    </div>

    <div v-if="card.docs_url" class="mt-4">
      <Button
        :label="__('Provider documentation')"
        icon-right="lucide-external-link"
        variant="ghost"
        :href="card.docs_url"
      />
    </div>
  </SettingsBody>
</template>


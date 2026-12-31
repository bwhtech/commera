<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { Alert, Button, ErrorMessage, FormControl, SettingsBody, toast } from 'frappe-ui'
import SettingsConfigHeader from '../SettingsConfigHeader.vue'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { personName, userActions } from '../../../data/users'

defineProps({
  canSendEmail: { type: Boolean, default: false },
})

const emit = defineEmits(['back', 'added'])

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const COLUMNS = 'grid grid-cols-[minmax(0,1fr)_1.75rem] items-center gap-2'

let lastRowId = 0
const newRow = (email = '') => ({ id: ++lastRowId, email })

const rows = ref([newRow()])
const form = ref(null)
const showErrors = ref(false)
const refusal = ref('')

const filledRows = computed(() => rows.value.filter((row) => row.email.trim()))
const invalidRows = computed(() => filledRows.value.filter((row) => !EMAIL_PATTERN.test(row.email.trim())))

onMounted(async () => {
  await nextTick()
  form.value?.querySelector('input')?.focus()
})

watch(
  rows,
  (current) => {
    splitPastedEmails(current)
    const last = current[current.length - 1]
    if (last.email.trim()) current.push(newRow())
  },
  { deep: true },
)

function splitPastedEmails(current) {
  const index = current.findIndex((row) => /[,;\s]\S/.test(row.email.trim()))
  if (index < 0) return
  const row = current[index]
  const [first, ...others] = row.email.split(/[,;\s]+/).filter(Boolean)
  row.email = first
  current.splice(index + 1, 0, ...others.map((email) => newRow(email)))
}

const isInvalid = (row) => showErrors.value && invalidRows.value.includes(row)

function reportOutcomes(outcomes) {
  const withStatus = (status) => outcomes.filter((outcome) => outcome.status === status)
  const added = withStatus('added')
  const invited = withStatus('invited')

  if (added.length && invited.length) toast.success(__('{0} added, {1} invited', [added.length, invited.length]))
  else if (added.length === 1) toast.success(__('{0} added', [personName(added[0])]))
  else if (added.length) toast.success(__('{0} users added', [added.length]))
  else if (invited.length === 1) toast.success(__('Invite sent to {0}', [invited[0].email]))
  else if (invited.length) toast.success(__('{0} invites sent', [invited.length]))
  else toast.info(__('Everyone here is already added or invited'))
}

async function submit() {
  showErrors.value = true
  refusal.value = ''
  if (!filledRows.value.length || invalidRows.value.length || userActions.loading.value) return

  const emails = filledRows.value.map(({ email }) => email.trim())
  const { data, error } = await userActions.attempt('add_users', { emails }, { quiet: true })
  if (error) {
    refusal.value = errorMessage(error)
    return
  }
  reportOutcomes(data)
  emit('added')
}
</script>

<template>
  <SettingsConfigHeader
    :title="__('Add users')"
    :description="__('Everyone you add gets full store admin access, including store settings and user management. Existing accounts join right away; everyone else gets a 3-day email invite.')"
    @back="emit('back')"
  >
    <template #actions>
      <Button
        variant="solid"
        theme="gray"
        :label="filledRows.length === 1 ? __('Add store admin') : __('Add store admins')"
        :loading="userActions.loading.value"
        :disabled="!filledRows.length"
        @click="submit"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <Alert
      v-if="!canSendEmail"
      class="mb-4"
      theme="amber"
      :title="__('This store cannot send email yet')"
      :description="__('You can add people who already have an account. To invite others, set up an outgoing email account in ERPNext.')"
    />

    <form ref="form" novalidate class="space-y-2" @submit.prevent="submit">
      <div :class="COLUMNS" class="text-sm text-ink-gray-5" aria-hidden="true">
        <span>{{ __('Email') }}</span>
      </div>

      <div v-for="(row, index) in rows" :key="row.id">
        <div :class="COLUMNS">
          <FormControl
            v-model="row.email"
            type="text"
            inputmode="email"
            autocomplete="off"
            placeholder="name@example.com"
            :aria-label="__('Email')"
            :aria-invalid="isInvalid(row)"
            :class="isInvalid(row) && '[&_input]:!border-outline-red-5'"
          />
          <Button
            v-if="index < rows.length - 1"
            variant="ghost"
            icon="lucide-x"
            :aria-label="__('Remove {0}', [row.email])"
            @click="rows.splice(index, 1)"
          />
        </div>
        <ErrorMessage
          v-if="isInvalid(row)"
          class="mt-1.5"
          :message="__('{0} is not an email address.', [row.email.trim()])"
        />
      </div>

      <ErrorMessage :message="refusal" />
      <button type="submit" class="hidden" tabindex="-1" aria-hidden="true" />
    </form>
  </SettingsBody>
</template>

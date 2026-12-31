<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { Button, Checkbox, ErrorMessage, FormControl, SettingsBody } from 'frappe-ui'
import SettingsConfigHeader from '../SettingsConfigHeader.vue'
import { storeName } from '../../../data/boot'
import { cloudActions } from '../../../data/commeraCloud'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'

const props = defineProps({
  connection: { type: Object, required: true },
})

const emit = defineEmits(['back', 'connected'])

const CODE_LENGTH = 6
const NEW_TEAM = 'new'

const step = ref('email')
const formRef = ref(null)
const error = ref('')
const loading = ref(false)
const isCodeResent = ref(false)
const challenge = ref('')
const account = ref(null)

const form = reactive({
  email: props.connection.user.email,
  code: '',
  team: NEW_TEAM,
  teamTitle: storeName.value,
  fullName: '',
  hasAcceptedTerms: false,
})

const teamOptions = computed(() => [
  ...(account.value?.teams ?? []).map((team) => ({ label: team.title, value: team.id })),
  { label: __('New team'), value: NEW_TEAM },
])
const isNewTeam = computed(() => form.team === NEW_TEAM)
const canConnect = computed(() => {
  if (isNewTeam.value && !form.teamTitle.trim()) return false
  return !account.value?.needs_profile || Boolean(form.fullName.trim() && form.hasAcceptedTerms)
})

async function run(method, params) {
  loading.value = true
  error.value = ''
  const { data, error: refusal } = await cloudActions.attempt(method, params, { quiet: true })
  loading.value = false
  if (!refusal) return { data }
  if (refusal.type === 'CloudSignInExpired') step.value = 'email'
  error.value = errorMessage(refusal)
  return null
}

async function sendCode() {
  const answer = await run('send_code', { email: form.email })
  if (!answer) return
  challenge.value = answer.data.challenge
  isCodeResent.value = step.value === 'code'
  form.code = ''
  step.value = 'code'
}

async function verifyCode() {
  if (loading.value) return
  const answer = await run('verify_code', { challenge: challenge.value, code: form.code })
  if (!answer) {
    form.code = ''
    focusFirstField()
    return
  }
  account.value = answer.data
  form.team = answer.data.teams[0]?.id ?? NEW_TEAM
  form.fullName = answer.data.full_name || props.connection.user.full_name
  step.value = 'store'
}

async function connectStore() {
  const needsProfile = account.value.needs_profile
  const answer = await run('connect_store', {
    ...(isNewTeam.value ? { team_title: form.teamTitle } : { team_id: form.team }),
    ...(needsProfile && { full_name: form.fullName, terms_version: account.value.terms_version }),
  })
  if (answer) emit('connected')
}

// A pasted or autofilled code goes on without a click.
watch(
  () => form.code,
  (code) => {
    const digits = code.replace(/\D/g, '').slice(0, CODE_LENGTH)
    if (digits !== code) form.code = digits
    else if (digits.length === CODE_LENGTH) verifyCode()
  },
)

// `autofocus` works only as a page loads, and each step replaces the form.
async function focusFirstField() {
  await nextTick()
  formRef.value?.querySelector('input')?.focus()
}
onMounted(focusFirstField)
watch(step, focusFirstField)

function changeEmail() {
  error.value = ''
  step.value = 'email'
}
</script>

<template>
  <SettingsConfigHeader
    :title="__('Connect to Commera Cloud')"
    :description="__('Your store must be public at {0}, because Commera Cloud checks that address.', [`https://${connection.hostname}`])"
    @back="$emit('back')"
  />

  <SettingsBody v-scroll-fade>
    <form v-if="step === 'email'" ref="formRef" class="flex max-w-sm flex-col gap-4 pt-2" @submit.prevent="sendCode">
      <FormControl
        v-model="form.email"
        type="email"
        size="md"
        autocomplete="email"
        required
        :label="__('Email')"
        :description="__('We send a 6-digit code to this address.')"
      />
      <ErrorMessage :message="error" />
      <Button class="self-start" type="submit" variant="solid" size="md" :label="__('Send code')" :loading="loading" />
    </form>

    <form v-else-if="step === 'code'" ref="formRef" class="flex max-w-sm flex-col gap-4 pt-2" @submit.prevent="verifyCode">
      <FormControl
        v-model="form.code"
        size="md"
        inputmode="numeric"
        autocomplete="one-time-code"
        dir="ltr"
        required
        :label="__('6-digit code')"
        :description="__('Sent to {0}', [form.email])"
        :disabled="loading"
      />
      <ErrorMessage :message="error" />
      <p v-if="isCodeResent && !error" class="text-base text-ink-gray-6" role="status">{{ __('We sent a new code.') }}</p>
      <div class="flex flex-wrap gap-2">
        <Button
          type="submit"
          variant="solid"
          size="md"
          :label="__('Continue')"
          :loading="loading"
          :disabled="form.code.length < CODE_LENGTH"
        />
        <Button size="md" variant="ghost" :label="__('Send a new code')" :disabled="loading" @click="sendCode" />
        <Button size="md" variant="ghost" :label="__('Use another email')" :disabled="loading" @click="changeEmail" />
      </div>
    </form>

    <form v-else ref="formRef" class="flex max-w-sm flex-col gap-5 pt-2" @submit.prevent="connectStore">
      <FormControl
        v-if="account.teams.length"
        v-model="form.team"
        type="select"
        size="md"
        :label="__('Team')"
        :options="teamOptions"
      />
      <FormControl
        v-if="isNewTeam"
        v-model="form.teamTitle"
        size="md"
        required
        :label="__('Business name')"
        :description="__('Names the team that owns this store in Commera Cloud.')"
      />
      <template v-if="account.needs_profile">
        <FormControl v-model="form.fullName" size="md" autocomplete="name" required :label="__('Your name')" />
        <div>
          <Checkbox v-model="form.hasAcceptedTerms" :label="__('I accept the terms of service and the privacy policy')" />
          <p class="mt-2 flex gap-4 ps-[1.35rem] text-sm">
            <a class="text-ink-gray-7 underline" :href="account.terms_url" target="_blank" rel="noopener noreferrer">{{ __('Terms of service') }}</a>
            <a class="text-ink-gray-7 underline" :href="account.privacy_url" target="_blank" rel="noopener noreferrer">{{ __('Privacy policy') }}</a>
          </p>
        </div>
      </template>
      <ErrorMessage :message="error" />
      <Button
        class="self-start"
        type="submit"
        variant="solid"
        size="md"
        :label="__('Connect store')"
        :loading="loading"
        :disabled="!canConnect"
      />
    </form>
  </SettingsBody>
</template>

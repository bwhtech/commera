<script setup>
import { computed, nextTick, onMounted, reactive, ref, useTemplateRef } from 'vue'
import { SettingsBody } from 'frappe-ui'
import SettingsConfigHeader from '../SettingsConfigHeader.vue'
import ConnectCodeStep from './ConnectCodeStep.vue'
import ConnectEmailStep from './ConnectEmailStep.vue'
import ConnectStoreStep from './ConnectStoreStep.vue'
import { storeName } from '../../../data/boot'
import { cloudActions } from '../../../data/commeraCloud'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { useCountdown } from '../../../utils/useCountdown'

const props = defineProps({
  connection: { type: Object, required: true },
  // Runs once the store is connected, and ends when the page behind this one is ready to show it.
  onConnected: { type: Function, required: true },
})

const emit = defineEmits(['back'])

// The code belongs to the email step, so Back from the store is one step and not two.
const STEPS = ['email', 'code', 'store']
const STEP_NUMBERS = { email: 1, code: 1, store: 2 }
const RESEND_SECONDS = 30

const step = ref('email')
const isForward = ref(true)
const stepView = useTemplateRef('stepView')
const running = ref('')
const refusal = ref(null)
const refusedMethod = ref('')
const resend = useCountdown()

const email = ref(props.connection.user.email)
const code = ref('')
// The last code sent, and the account it opened. Both hold for one email address.
const sent = reactive({ email: '', challenge: '', isRepeat: false })
const account = ref(null)
const store = ref(null)
let storeOwner = ''

const error = computed(() => (refusal.value ? errorMessage(refusal.value) : ''))
// Going back with the same address sends nothing, so the button must not say that it does.
const isSameEmail = computed(() => email.value.trim() === sent.email && Boolean(account.value || sent.challenge))
const isCodeRefused = computed(() => refusal.value?.type === 'CloudCodeError')

const focusStep = () => nextTick(() => stepView.value?.focus())
onMounted(focusStep)

function goTo(name) {
  if (name !== step.value) {
    isForward.value = STEPS.indexOf(name) > STEPS.indexOf(step.value)
    step.value = name
  }
  focusStep()
}

function goBack() {
  refusal.value = null
  if (step.value === 'email') emit('back')
  else goTo('email')
}

async function run(method, params) {
  running.value = method
  refusal.value = null
  const { data, error: refused } = await cloudActions.attempt(method, params, { quiet: true })
  running.value = ''
  refusal.value = refused
  refusedMethod.value = refused ? method : ''
  if (refused?.type === 'CloudSignInError') {
    account.value = null
    sent.challenge = ''
    goTo('email')
  } else if (refused) focusStep()
  return refused ? null : { data }
}

// The same address asks for no second code: the code step has its own button for that.
function submitEmail() {
  if (!isSameEmail.value) return sendCode()
  goTo(account.value ? 'store' : 'code')
}

async function sendCode() {
  const address = email.value.trim()
  const isRepeat = step.value === 'code'
  const answer = await run('send_code', { email: address })
  if (!answer) return
  Object.assign(sent, { email: address, challenge: answer.data.challenge, isRepeat })
  account.value = null
  code.value = ''
  resend.start(RESEND_SECONDS)
  goTo('code')
}

async function verifyCode() {
  if (running.value) return
  const answer = await run('verify_code', { challenge: sent.challenge, code: code.value })
  if (!answer) {
    if (isCodeRefused.value) code.value = ''
    return
  }
  account.value = answer.data
  draftStore(answer.data)
  code.value = ''
  goTo('store')
}

// What the merchant typed and accepted holds for one account, and for one version of the terms.
function draftStore({ teams, full_name: fullName, terms_version: termsVersion }) {
  const owner = `${sent.email} ${termsVersion}`
  if (owner === storeOwner) return
  storeOwner = owner
  store.value = {
    // With more than one business, the merchant chooses, so no store joins the wrong one.
    team: teams.length > 1 ? null : (teams[0]?.id ?? ''),
    teamTitle: storeName.value,
    fullName: fullName || props.connection.user.full_name,
    hasAcceptedTerms: false,
  }
}

async function connectStore() {
  const { team, teamTitle, fullName } = store.value
  const answer = await run('connect_store', {
    ...(team ? { team_id: team } : { team_title: teamTitle.trim() }),
    ...(account.value.needs_profile && { full_name: fullName.trim(), terms_version: account.value.terms_version }),
  })
  if (!answer) return
  running.value = 'open_page'
  await props.onConnected()
}
</script>

<template>
  <SettingsConfigHeader
    :title="__('Connect your store')"
    :description="__('Step {0} of {1}', [STEP_NUMBERS[step], STEP_NUMBERS.store])"
    :is-back-disabled="Boolean(running)"
    @back="goBack"
  />

  <SettingsBody v-scroll-fade>
    <div class="pt-3">
      <Transition
        appear
        appear-from-class="cloud-slide-from"
        appear-active-class="cloud-slide-active"
        :name="isForward ? 'step-forward' : 'step-back'"
      >
        <ConnectEmailStep
          v-if="step === 'email'"
          ref="stepView"
          v-model="email"
          :error="error"
          :is-same-email="isSameEmail"
          :loading="running === 'send_code'"
          @edit="refusal = null"
          @submit="submitEmail"
        />
        <ConnectCodeStep
          v-else-if="step === 'code'"
          ref="stepView"
          v-model="code"
          :email="sent.email"
          :error="error"
          :is-refused="isCodeRefused"
          :can-retry="refusedMethod === 'verify_code' && !isCodeRefused"
          :is-checking="running === 'verify_code'"
          :is-sending="running === 'send_code'"
          :has-resent="sent.isRepeat"
          :seconds-to-resend="resend.seconds.value"
          @edit="refusal = null"
          @submit="verifyCode"
          @resend="sendCode"
        />
        <ConnectStoreStep
          v-else
          ref="stepView"
          v-model="store"
          :account="account"
          :hostname="connection.hostname"
          :error="error"
          :loading="Boolean(running)"
          :is-connected="running === 'open_page'"
          @submit="connectStore"
        />
      </Transition>
    </div>
  </SettingsBody>
</template>

<style scoped>
.step-forward-enter-active,
.step-back-enter-active {
  transition: opacity 200ms theme('transitionTimingFunction.out-strong'), transform 200ms theme('transitionTimingFunction.out-strong');
}

/* The first step takes the focus as it arrives, so it only moves: a field that fades in hides its focus. */
.cloud-slide-active {
  transition: transform 200ms theme('transitionTimingFunction.out-strong');
}

/* The old step goes at once, so two titles never overlap. */
.step-forward-leave-active,
.step-back-leave-active {
  display: none;
}

.step-forward-enter-from,
.step-back-enter-from {
  opacity: 0;
}

@media (prefers-reduced-motion: no-preference) {
  .cloud-slide-from,
  .step-forward-enter-from,
  [dir='rtl'] .step-back-enter-from {
    transform: translateX(16px);
  }

  .step-back-enter-from,
  [dir='rtl'] .cloud-slide-from,
  [dir='rtl'] .step-forward-enter-from {
    transform: translateX(-16px);
  }
}
</style>

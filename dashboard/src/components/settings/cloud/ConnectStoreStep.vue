<script setup>
import { computed, nextTick, ref, useId } from 'vue'
import { Button, Checkbox, FormControl } from 'frappe-ui'
import ConnectStep from './ConnectStep.vue'
import { isolate } from '../../../data/cloudPlan'
import { __ } from '../../../data/translation'

const props = defineProps({
  account: { type: Object, required: true },
  hostname: { type: String, required: true },
  error: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  // The store is connected, and its page is on the way.
  isConnected: { type: Boolean, default: false },
})

const emit = defineEmits(['submit'])
// { team, teamTitle, fullName, hasAcceptedTerms }, where an empty team means a new one, and null means none chosen.
const form = defineModel({ type: Object, required: true })

const NEW = 'new'
const step = ref(null)
const statusId = useId()
const hasTried = ref(false)

const policies = computed(() => [
  { label: __('Terms of service'), url: props.account.terms_url },
  { label: __('Privacy policy'), url: props.account.privacy_url },
])

const hasTeams = computed(() => props.account.teams.length > 0)
const teamOptions = computed(() => [
  ...props.account.teams.map((team) => ({ label: team.title, value: team.id })),
  { label: __('New business'), value: NEW },
])
const team = computed({
  get: () => (form.value.team === '' ? NEW : form.value.team),
  set: (value) => (form.value.team = value === NEW ? '' : value),
})

const problems = computed(() => {
  const { team, teamTitle, fullName, hasAcceptedTerms } = form.value
  const needsProfile = props.account.needs_profile
  return {
    team: team === null && __('Choose a business.'),
    teamTitle: team === '' && !teamTitle.trim() && __('Enter your business name.'),
    fullName: needsProfile && !fullName.trim() && __('Enter your name.'),
    terms: needsProfile && !hasAcceptedTerms && __('Accept the terms to continue.'),
  }
})
const status = computed(() => {
  if (props.isConnected) return __('Connected. Opening your plan…')
  if (props.loading) return __('Checking that {0} is public. This can take up to 10 seconds.', [isolate(props.hostname)])
  return props.error
})
const shown = (field) => (hasTried.value && problems.value[field]) || undefined

async function submit() {
  hasTried.value = true
  if (Object.values(problems.value).some(Boolean)) {
    await nextTick()
    return step.value.focus()
  }
  step.value.holdFocus()
  emit('submit')
}

// After a refused check there is no field to fix, so the button to try again takes the focus.
defineExpose({ focus: () => (props.error ? step.value.focusSubmit() : step.value.focus()) })
</script>

<template>
  <ConnectStep ref="step" :title="hasTeams ? __('Choose your business') : __('Name your business')" :status="status" @submit="submit">
    <template #description>
      {{ hasTeams ? __('Your store joins the business you choose.') : __('You can add more stores to it later.') }}
    </template>

    <FormControl
      v-if="hasTeams"
      v-model="team"
      class="max-sm:[&_button]:h-11"
      type="select"
      size="md"
      :label="__('Business')"
      :placeholder="__('Choose a business')"
      :options="teamOptions"
      :error="shown('team')"
      :disabled="loading"
    />
    <FormControl
      v-if="form.team === ''"
      v-model="form.teamTitle"
      class="max-sm:[&_input]:h-11"
      size="md"
      autocomplete="organization"
      :label="__('Business name')"
      :error="shown('teamTitle')"
      :disabled="loading"
    />
    <template v-if="account.needs_profile">
      <FormControl
        v-model="form.fullName"
        class="max-sm:[&_input]:h-11"
        size="md"
        autocomplete="name"
        :label="__('Your name')"
        :error="shown('fullName')"
        :disabled="loading"
      />
      <Checkbox
        v-model="form.hasAcceptedTerms"
        class="terms"
        :class="{ 'is-busy': loading }"
        :label="__('I accept the terms and the privacy policy')"
        :error="shown('terms')"
        :disabled="loading"
      >
        <!-- Outside the label, because a phone sends a tap near a link to the link, and not to the box. -->
        <template #description>
          <span class="flex flex-wrap gap-x-4 gap-y-2">
            <a v-for="policy in policies" :key="policy.url" :href="policy.url" target="_blank" rel="noopener noreferrer" :tabindex="loading ? -1 : undefined">{{
              policy.label
            }}</a>
          </span>
        </template>
      </Checkbox>
    </template>

    <div>
      <Button
        class="max-sm:h-11 max-sm:w-full"
        type="submit"
        variant="solid"
        size="md"
        :label="__('Connect store')"
        :loading="loading"
        :aria-describedby="statusId"
      />
      <!-- The note, the wait, and the refusal share one place, so the form stays still. -->
      <p
        :id="statusId"
        class="mt-2.5 min-h-10 text-pretty text-base leading-5 [overflow-wrap:anywhere]"
        :class="error && !loading ? 'text-ink-red-7' : 'text-ink-gray-6'"
        aria-live="polite"
      >
        {{ status || __('We check that {0} is public.', [isolate(hostname)]) }}
      </p>
    </div>
  </ConnectStep>
</template>

<style scoped>
/* Underlined, because the Arabic font has no medium weight to mark a link with. */
.terms a {
  @apply whitespace-nowrap rounded-1 font-medium text-ink-gray-8 underline underline-offset-2;
  text-decoration-color: var(--outline-gray-4);
}

.terms.is-busy a {
  @apply pointer-events-none text-inherit;
}

@media (hover: hover) {
  .terms a:hover {
    text-decoration-color: currentColor;
  }
}

/* The one box the merchant must tick: the label reaches over it, and answers a finger across 44px. */
@media (pointer: coarse) {
  .terms :deep(> div:first-child) {
    @apply items-start;
  }

  .terms :deep(label) {
    @apply -mb-2 -ms-[1.375rem] -mt-[0.9375rem] py-[0.9375rem] ps-[1.375rem];
  }
}
</style>

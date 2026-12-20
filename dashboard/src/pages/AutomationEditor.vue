<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AutomationBuilder } from '@framework/ui/AutomationBuilder'
import { registerCommeraAutomationStyles } from '../components/automations/automationStyles'
import { AUTOMATION_DOCTYPE_QUERY } from '../data/automations'
import { currentUser } from '../data/boot'
import { __ } from '../data/translation'
import { openSettings } from '../ia/settingsRoute'
import { useUnsavedGuard } from '../utils/useUnsavedGuard'

registerCommeraAutomationStyles()

const route = useRoute()
const router = useRouter()

const dirty = ref(false)
const closingFromBuilder = ref(false)
const justSavedName = ref('')
const mountedName = ref(route.params.id ? String(route.params.id) : '')
const editorKey = ref(mountedName.value || 'new')

const initialDoctype = computed(() =>
  typeof route.query.doctype === 'string' ? route.query.doctype : '',
)

const parentLabel = computed(() =>
  route.query.from === 'checkout' ? __('Checkout settings') : __('Automations'),
)

watch(
  () => (route.params.id ? String(route.params.id) : ''),
  (nextId) => {
    if (nextId && nextId === justSavedName.value) {
      justSavedName.value = ''
      return
    }
    mountedName.value = nextId
    editorKey.value = nextId || 'new'
  },
)

useUnsavedGuard({
  dirty: computed(() => dirty.value && !closingFromBuilder.value),
  title: __('Discard unsaved automation changes?'),
  message: __('The changes you have not saved are lost.'),
  confirmLabel: __('Discard'),
  skipUpdate: (to) => String(to.params.id || '') === justSavedName.value,
})

function onSaved(saved) {
  if (!saved?.name || route.params.id) return
  dirty.value = false
  justSavedName.value = saved.name
  router.replace({ name: 'AutomationEditor', params: { id: saved.name }, query: route.query })
}

async function onClose() {
  closingFromBuilder.value = true
  const backToCheckout = route.query.from === 'checkout'
  await router.push({ name: 'Automations' })
  // Settings renders over the current shell page; land on Automations first so closing it never re-enters fullscreen.
  if (backToCheckout) openSettings('checkout')
}
</script>

<template>
  <div class="h-dvh w-full bg-surface-base">
    <AutomationBuilder
      :key="editorKey"
      :automation-name="mountedName"
      :doctype="initialDoctype"
      :parent-label="parentLabel"
      :doctype-query="AUTOMATION_DOCTYPE_QUERY"
      :run-as-user="currentUser"
      @update:dirty="dirty = $event"
      @saved="onSaved"
      @close="onClose"
    />
  </div>
</template>

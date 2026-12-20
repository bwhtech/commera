<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { AutomationBuilder } from '@framework/ui/AutomationBuilder'
import { registerCommeraAutomationStyles } from '../components/automations/automationStyles'
import { AUTOMATION_DOCTYPE_QUERY } from '../data/automations'
import { currentUser, isSystemManager } from '../data/boot'
import { __ } from '../data/translation'
import { openSettings } from '../ia/settingsRoute'
import { useUnsavedGuard } from '../utils/useUnsavedGuard'

registerCommeraAutomationStyles()

const route = useRoute()
const router = useRouter()

const routeFlowId = (id) => (id && id !== 'new' ? String(id) : '')

const dirty = ref(false)
const closingFromBuilder = ref(false)
const justSavedName = ref('')
const mountedName = ref(routeFlowId(route.params.id))
const editorKey = ref(mountedName.value || 'new')

const initialDoctype = computed(() =>
  typeof route.query.doctype === 'string' ? route.query.doctype : '',
)

// System Managers keep full Run As control on existing flows; non-System Managers pin to themselves.
const runAsUser = computed(() => (isSystemManager ? '' : currentUser))

const parentLabel = computed(() =>
  route.query.from === 'checkout' ? __('Checkout settings') : __('Automations'),
)

watch(
  () => routeFlowId(route.params.id),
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
  skipUpdate: (to) => routeFlowId(to.params.id) === justSavedName.value,
})

function onSaved(saved) {
  if (!saved?.name || routeFlowId(route.params.id) === saved.name) return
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
      :run-as-user="runAsUser"
      @update:dirty="dirty = $event"
      @saved="onSaved"
      @close="onClose"
    />
  </div>
</template>

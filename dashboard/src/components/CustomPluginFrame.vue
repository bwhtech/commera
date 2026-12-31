<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useTitle } from '@vueuse/core'
import { Button } from 'frappe-ui'
import Island from '@framework/ui/island/Island.vue'
import { currentUser, language } from '../data/boot'
import { useStudioBuild } from '../data/customPlugins'
import { __ } from '../data/translation'
import { pluginPath } from '../ia/plugins'
import { getSocket } from '../socket'
import { clickedDashboardPath } from '../utils/dashboardLink'
import AppPageHeader from './AppPageHeader.vue'
import EmptyState from './EmptyState.vue'
import PageBody from './PageBody.vue'

const props = defineProps({
  // The plugin's row in the boot's `apps`: { app, title, studio_app, state, has_root_page, studio_url }.
  plugin: { type: Object, required: true },
  segments: { type: Array, default: () => [] },
  query: { type: Object, default: () => ({}) },
})

const router = useRouter()
const pageTitle = ref('')
const title = computed(() => pageTitle.value || props.plugin.title)
useTitle(title, { restoreOnUnmount: (original) => original })

const isBuilding = props.plugin.state === 'building'
const hasFailed = ref(props.plugin.state !== 'live' && !isBuilding)

function reloadPage() {
  window.location.reload()
}
// The boot holds the plugin's state, so only a page load can open it.
const { isSlow: isSlowBuild } = useStudioBuild(props.plugin.studio_app, isBuilding, reloadPage)

const failureTitle = __("{0} can't open", [props.plugin.title])
const failureHelp = props.plugin.studio_url
  ? __('Publish it again in Studio, then reload this page.')
  : __('Reload this page. If it still fails, ask the person who built it to publish it again.')

function fail(error) {
  hasFailed.value = true
  pageTitle.value = ''
  console.error(`[commera plugin ${props.plugin.app}]`, error)
}

const context = { user: currentUser, locale: language, socket: getSocket() }

function followIsland(segments, query) {
  router.push({ path: pluginPath(props.plugin.app, segments), query })
}

function openDashboardLink(event) {
  const path = clickedDashboardPath(event, router.options.history.base)
  if (path === null) return
  event.preventDefault()
  router.push(path)
}
</script>

<template>
  <AppPageHeader :title="title" />

  <PageBody v-if="isBuilding">
    <EmptyState
      class="text-balance"
      icon="lucide-hammer"
      :title="__('Getting the pages ready')"
      :description="
        isSlowBuild
          ? __('This is taking longer than usual. The page still opens automatically.')
          : __('This usually takes less than a minute. The page opens automatically.')
      "
    >
      <template v-if="isSlowBuild" #actions>
        <Button :label="__('Reload page')" icon-left="lucide-rotate-cw" @click="reloadPage" />
      </template>
    </EmptyState>
  </PageBody>
  <PageBody v-else-if="hasFailed">
    <EmptyState icon="lucide-circle-x text-ink-red-5" :title="failureTitle" :description="failureHelp">
      <template #actions>
        <Button
          v-if="plugin.studio_url"
          variant="solid"
          theme="gray"
          :label="__('Open in Studio')"
          icon-left="lucide-external-link"
          :href="plugin.studio_url"
        />
        <Button :label="__('Reload page')" icon-left="lucide-rotate-cw" @click="reloadPage" />
      </template>
    </EmptyState>
  </PageBody>
  <!-- An island takes every listener as its own prop, so the click is caught around it. -->
  <div v-else class="h-full" @click="openDashboardLink">
    <Island
      :name="`frappe.studio.${plugin.studio_app}`"
      :context="context"
      :route="segments"
      :query="query"
      @title="pageTitle = $event"
      @route="followIsland"
      @error="fail"
    />
  </div>
</template>

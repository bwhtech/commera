<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dropdown } from 'frappe-ui'
import Island from '@framework/ui/island/Island.vue'
import AppPageHeader from '../../components/AppPageHeader.vue'
import EmptyState from '../../components/EmptyState.vue'
import RefundsCard from '../../components/RefundsCard.vue'
import { INSIGHTS_DASHBOARDS, toMenuOptions } from '../../data/analytics'
import { currentUser, hasInsights, isSystemManager, language } from '../../data/boot'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { REPORTS } from '../../ia/navItems'

const props = defineProps({ report: { type: String, required: true } })

const actions = ref([])
const error = ref('')

const dashboard = computed(() => INSIGHTS_DASHBOARDS[props.report])
const title = computed(() => REPORTS.find(({ to }) => to === `/analytics/${props.report}`)?.label ?? '')
const menuOptions = computed(() => toMenuOptions(actions.value))
const hostContext = { user: currentUser, locale: language }

watch(dashboard, () => {
  actions.value = []
  error.value = ''
})

function reload() {
  window.location.reload()
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <AppPageHeader
      :title="title"
      :breadcrumbs="[{ label: __('Analytics'), route: '/analytics' }, { label: title }]"
    >
      <template v-if="menuOptions.length" #actions>
        <Dropdown :options="menuOptions" align="end">
          <Button variant="ghost" icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
      </template>
    </AppPageHeader>

    <EmptyState
      v-if="!hasInsights"
      icon="lucide-chart-line"
      :title="__('This report needs Frappe Insights')"
      :description="
        isSystemManager
          ? __('Install or update the Insights app on this site. Your sales, storefront, inventory, and customer dashboards then show here.')
          : __('Ask a site admin to install or update the Insights app. Your dashboards then show here.')
      "
    />
    <EmptyState
      v-else-if="error"
      icon="lucide-triangle-alert"
      :title="__('This dashboard did not load')"
      :description="error"
    >
      <Button variant="solid" :label="__('Reload')" @click="reload" />
    </EmptyState>
    <!-- The island scrolls inside itself, so it needs a bounded height. -->
    <div v-else class="flex min-h-0 flex-1 flex-col">
      <RefundsCard v-if="report === 'sales'" class="mx-4 mt-4 shrink-0" />
      <Island
        :key="dashboard"
        class="min-h-0 flex-1"
        name="insights.dashboard"
        :dashboard="dashboard"
        :context="hostContext"
        @actions="actions = $event"
        @error="error = errorMessage($event, __('Check your connection, then reload this page.'))"
      />
    </div>
  </div>
</template>

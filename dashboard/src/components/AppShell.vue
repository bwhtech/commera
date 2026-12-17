<script setup>
import { computed, h } from 'vue'
import { useRoute } from 'vue-router'
import { DesktopShell, ScrollArea, Sidebar, SidebarHeader } from 'frappe-ui'
import { activeNavTarget, productName, sections } from '../ia/nav'
import logoUrl from '../assets/commera.svg'
import { useAccountMenu } from '../data/account'
import { __ } from '../data/translation'
import { useMethodRead } from '../data/api'
import { b2bEnabled, storeName } from '../data/boot'
import { sidebarCollapsed, toggleSidebar } from '../ia/sidebar'
import NavSection from './NavSection.vue'
import SidebarEdge from './SidebarEdge.vue'
import TrialCard from './TrialCard.vue'

const route = useRoute()

const activeTarget = computed(() => activeNavTarget(route.path))
const visibleSections = computed(() =>
  sections.map((section) => ({
    ...section,
    items: section.items.filter((item) => item.to !== '/quotes' || b2bEnabled.value),
  })),
)

const accountMenu = useAccountMenu()

// Desk is not in `add_to_apps_screen`, so prepend it; drop Commera itself.
const DESK_APP = { name: 'frappe', title: 'Desk', logo: '/assets/frappe/images/framework.png', route: '/desk' }

const installedApps = useMethodRead('frappe.apps.get_apps', {
  quiet: true,
  transform: (apps) => [DESK_APP, ...apps.filter((app) => app.name !== 'commera')],
})

// A full page load, not a router push: every other app is its own SPA or Desk,
// outside this router's /commera base.
const appsMenuItems = computed(() =>
  (installedApps.data ?? [DESK_APP]).map((app) => ({
    label: app.title,
    slots: { prefix: () => h('img', { src: app.logo, alt: '', class: 'size-5 rounded-sm object-contain' }) },
    onClick: () => window.location.assign(app.route),
  })),
)

const headerMenu = computed(() => [
  { label: __('Apps'), icon: 'lucide-layout-grid', submenu: appsMenuItems.value },
  ...accountMenu,
])
</script>

<template>
  <div class="h-screen w-full bg-surface-base text-ink-gray-9">
    <DesktopShell :scroll="!route.meta.split">
      <template #sidebar>
        <Sidebar
          id="commera-sidebar"
          width="14rem"
          collapsed-width="3rem"
          :collapsed="sidebarCollapsed"
          class="motion-reduce:transition-none"
        >
          <div class="flex h-full flex-col p-2">
            <SidebarHeader
              :title="productName"
              :subtitle="storeName"
              :menu-items="headerMenu"
              class="transition-[margin] duration-300 ease-in-out motion-reduce:transition-none"
              :class="sidebarCollapsed ? '-ms-2' : ''"
            >
              <template #prefix>
                <img :src="logoUrl" alt="" class="h-full w-full object-cover" />
              </template>
            </SidebarHeader>
            <ScrollArea v-scroll-fade class="min-h-0 flex-1" viewport-class="pt-1 pb-10">
              <NavSection v-for="section in visibleSections" :key="section.id" :section="section" :active-target="activeTarget" />
            </ScrollArea>
            <!-- A narrow icon rail has no room for the card. -->
            <TrialCard v-if="!sidebarCollapsed" />
          </div>
        </Sidebar>
        <SidebarEdge controls="commera-sidebar" :collapsed="sidebarCollapsed" :label="__('sidebar')" @toggle="toggleSidebar" />
      </template>

      <slot />
    </DesktopShell>
  </div>
</template>


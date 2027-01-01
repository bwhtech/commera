<script setup>
import { computed, defineAsyncComponent, provide, ref, shallowReactive, watch } from 'vue'
import { DialogTitle } from 'reka-ui'
import { START_LOCATION, routeLocationKey } from 'vue-router'
import { useDebounceFn, useEventListener, useMounted } from '@vueuse/core'
import { FrappeUIProvider, PageHeader, Spinner } from 'frappe-ui'
import moduleIcons from '../../commera/public/icons/module-icons.svg?raw'
import { isAdmin } from './data/boot'
import { storeSetup } from './data/onboarding'
import { onboardingOpen } from './ia/onboarding'
import { arrivalFailed, isArriving, shellRoute, visibleRoute } from './ia/settingsRoute'
import { findPage } from './ia/plugins'
import { isFullscreenAt, useIsMobile } from './utils/useIsMobile'
import AppShell from './components/AppShell.vue'
import PageLoadError from './components/PageLoadError.vue'
import AppSettingsDialog from './components/settings/AppSettingsDialog.vue'
import SearchPalette from './components/SearchPalette.vue'
import ImportDialog from './components/import/ImportDialog.vue'
import AddProductDialog from './components/AddProductDialog.vue'
import DialogShell from './components/DialogShell.vue'
import ReleaseTour from './components/whatsNew/ReleaseTour.vue'
import { whatsNewOpen } from './ia/whatsNew'
import AppearanceDialog from './components/AppearanceDialog.vue'
import LanguageDialog from './components/LanguageDialog.vue'
import ConfirmDialog from './components/ConfirmDialog.vue'
import PromptDialog from './components/PromptDialog.vue'
import { EmailComposerHost } from '@framework/ui/components/Composer'
import { closeEmailOnEscape, emailSubject, fitEmailWindow, keepEmailWindowOnScreen } from './data/recordEmail'
import { emailWriterState } from '@framework/ui/components/Composer'

// frappe-ui ships MobileShell alongside DesktopShell rather than as a responsive variant,
// so the layout is picked per viewport. The phone bundle is lazy.
const isMobileViewport = useIsMobile()
// Capture, so it runs before the shared editor's Escape empties the email.
useEventListener('keydown', closeEmailOnEscape, { capture: true })
// Sync, so the stored position is refit before the writer mounts and reads it.
watch(() => emailWriterState.open, (open) => open && fitEmailWindow(), { flush: 'sync' })
useEventListener('resize', useDebounceFn(keepEmailWindowOnScreen, 200))
const MobileLayout = defineAsyncComponent(() => import('./components/MobileLayout.vue'))
const Layout = computed(() => (isMobileViewport.value ? MobileLayout : AppShell))
// The page renders once, outside both shells, and is teleported into whichever one is up: swapping
// shells at the breakpoint would otherwise remount the page and drop whatever it held unsaved.
const pageOutlet = ref(null)
const tourFooter = ref(null)
// The outlet ref is set once the app has mounted. A page rendered before that is moved into it,
// and a moved iframe reloads, so the editors' previews loaded twice.
const isMounted = useMounted()
// Plugin pages share one route, so a plugin page declares `fullscreen` in its own `plugin` block instead of the meta.
const isFullscreen = computed(() => {
  const { name, params, meta } = shellRoute.value
  const fullscreen = name === 'PluginPage' ? findPage(params.app, params.page)?.fullscreen : meta.fullscreen
  return isFullscreenAt(fullscreen, isMobileViewport.value)
})
const isShellPage = computed(() => isMounted.value && !onboardingOpen.value && !isFullscreen.value)
const OnboardingFlow = defineAsyncComponent(() => import('./components/onboarding/OnboardingFlow.vue'))

// The add-product dialog reads collections and attributes as it mounts, which only exist once the
// store setup has made the company, so during onboarding it waits for that.
const canAddProducts = computed(() => !onboardingOpen.value || storeSetup.status === 'done')

// `<router-view :route>` does not override what `useRoute()` injects, so the same location
// goes under vue-router's own key or every page behind the dialog loses its params.
const injectedRoute = {}
for (const key in START_LOCATION) {
  Object.defineProperty(injectedRoute, key, { get: () => shellRoute.value[key], enumerable: true })
}
provide(routeLocationKey, shallowReactive(injectedRoute))
</script>

<template>
  <FrappeUIProvider>
    <div hidden v-html="moduleIcons" />
    <!-- Onboarding replaces the shell rather than covering it: every screen behind it reads a
         company that does not exist yet on a fresh site. -->
    <OnboardingFlow v-if="onboardingOpen" />
    <template v-else-if="isFullscreen">
      <!-- A fullscreen page has no shell to paint while its chunk loads. The spinner shows only past 300ms,
           so a fast load never flashes it; fixed, so the frame it lingers for cannot push the page down. -->
      <Transition appear enter-active-class="transition-opacity duration-200 delay-300" enter-from-class="opacity-0">
        <div v-if="isArriving" class="fixed inset-0 flex items-center justify-center bg-surface-base">
          <PageLoadError v-if="arrivalFailed" />
          <Spinner v-else class="size-5 text-ink-gray-5" :aria-label="__('Loading…')" />
        </div>
      </Transition>
      <router-view :route="visibleRoute" />
    </template>
    <component :is="Layout" v-else>
      <div ref="pageOutlet" class="contents" />
    </component>
    <!-- Between shells (the phone one loads lazily) the page waits here, hidden but still mounted. -->
    <div v-if="isShellPage" hidden>
      <Teleport :to="pageOutlet" :disabled="!pageOutlet">
        <!-- Holds the page header's row while the page's chunk loads: the shell paints first, and the
             header arriving with the page pushed the content area down 48px. -->
        <PageHeader v-if="isArriving" aria-hidden="true" />
        <PageLoadError v-if="arrivalFailed" />
        <router-view :route="visibleRoute" />
      </Teleport>
    </div>

    <!-- Both shells share these dialogs. Settings and search fetch on mount and must wait for onboarding. -->
    <AppSettingsDialog v-if="!onboardingOpen" />
    <template v-if="isAdmin">
      <DialogShell v-model:open="whatsNewOpen" :title="__('What\'s new')" close-button="always" :footer-divider="false">
        <template #title>
          <DialogTitle class="min-w-0 flex-1 text-lg-medium leading-7 text-ink-gray-7">{{ __("What's new") }}</DialogTitle>
        </template>
        <template #footer><div ref="tourFooter" /></template>
        <ReleaseTour :footer-target="tourFooter" @done="whatsNewOpen = false" />
      </DialogShell>
      <SearchPalette v-if="!onboardingOpen" />
      <ImportDialog />
      <AddProductDialog v-if="canAddProducts" />
    </template>
    <AppearanceDialog />
    <LanguageDialog />
    <EmailComposerHost :subject="emailSubject" />
    <!-- Last, so a leave guard asked over an open dialog draws on top of it. Outside the admin
         check: a guard can fire on any page. -->
    <PromptDialog />
    <ConfirmDialog />
  </FrappeUIProvider>
</template>

<style>
/* Desk supplies these soft icon rules in common/icons.scss. The dashboard loads its own CSS. */
.soft-icon {
  fill: none;
  stroke: currentColor;
  stroke-width: var(--soft-stroke, 1.5);
  stroke-linecap: round;
  stroke-linejoin: round;
}

.soft-body,
.soft-layer {
  fill: currentColor;
  fill-opacity: var(--soft-tint, 0.1);
}

.soft-layer,
.soft-accent {
  stroke: none;
}

.soft-accent {
  fill: currentColor;
  fill-opacity: var(--soft-accent, 0.5);
}

.soft-accent-line {
  stroke-opacity: var(--soft-accent, 0.5);
}
</style>

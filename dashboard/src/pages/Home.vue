<script setup>
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Button, Dialog, toast, useColorScheme } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import StorefrontPreview from '../components/home/StorefrontPreview.vue'
import StoreOverview from '../components/home/StoreOverview.vue'
import TaskHeading from '../components/home/TaskHeading.vue'
import TaskList from '../components/home/TaskList.vue'
import TaskListSkeleton from '../components/home/TaskListSkeleton.vue'
import SkeletonText from '../components/SkeletonText.vue'
import { canPublish, isMcpSettingsAvailable } from '../data/boot'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { areDomainsKnown, customDomain, loadDomains } from '../data/cloudDomains'
import { onSettingsClose } from '../ia/settings'
import { importsLanded } from '../data/importFlow'
import { openAddProduct } from '../data/addProduct'
import { buildHomeTasks, describePublishWarning, describeStoreStatus, storeSlug } from '../data/home'
import { isStorefrontPublished } from '../data/storefront'
import { __ } from '../data/translation'
import { dismissTask, dismissedTasks, homeArrival, lastTaskLayout, restoreTasks } from '../ia/homeTasks'
import { lookFor } from '../ia/onboarding'

const router = useRouter()
const homeRequest = useAdminRead('home.get_home')
const publishAction = useAdminAction('home.set_storefront_published')

const home = computed(() => homeRequest.data)
onSettingsClose(() => homeRequest.reload())
watch(importsLanded, () => homeRequest.reload())

watch(home, (record) => {
  if (record) isStorefrontPublished.value = record.published
})

const { resolvedColorScheme } = useColorScheme()
const previewImage = computed(() =>
  resolvedColorScheme.value === 'dark' ? home.value?.preview?.image_dark : home.value?.preview?.image,
)

onMounted(loadDomains)

const ConnectAgentDialog = defineAsyncComponent(() => import('../components/onboarding/ConnectAgentDialog.vue'))
const arrival = homeArrival.value
homeArrival.value = null
// Each beat starts closer to the last and travels less, so the three land as one wave.
const ENTRANCES = {
  load: { duration: 'duration-300', delays: ['delay-0', 'delay-[40ms]', 'delay-[70ms]'] },
  onboarding: { duration: 'duration-500', delays: ['delay-0', 'delay-[90ms]', 'delay-[150ms]'] },
}
const RISES = ['translate-y-2', 'translate-y-1.5', 'translate-y-0']
const timing = ENTRANCES[arrival] ?? ENTRANCES.load
const entrance = (step) => ({
  appear: Boolean(arrival),
  enterActiveClass: ['transition-[opacity,transform] ease-out-strong motion-reduce:delay-0', timing.duration, timing.delays[step]].join(' '),
  enterFromClass: ['opacity-0 motion-reduce:translate-y-0', RISES[step]].join(' '),
})

const isLive = isStorefrontPublished
const host = computed(() => customDomain.value?.status === 'connected' ? customDomain.value.name : window.location.host)
const storeUrl = computed(() => `${window.location.protocol}//${host.value}/`)

const tasks = computed(() =>
  home.value
    ? buildHomeTasks(home.value, customDomain.value, window.location.host).map((task) =>
        task.key === 'products' ? { ...task, onAction: openAddProduct } : task,
      )
    : [],
)
const openTasks = computed(() => tasks.value.filter((task) => !task.done))
const visibleTasks = computed(() => openTasks.value.filter((task) => !dismissedTasks.value.includes(task.key)))
const doneCount = computed(() => tasks.value.length - openTasks.value.length)
const dismissedCount = computed(() => openTasks.value.length - visibleTasks.value.length)
const blockers = computed(() => openTasks.value.filter((task) => task.required))

// A live store with nothing open drops the section; every task dismissed leaves the caught-up note.
// Saved only once the domains are known too: a domain task can still arrive after Home's read.
const taskLayout = computed(() => {
  if (!home.value || !areDomainsKnown.value) return null
  if (isLive.value && !openTasks.value.length) return 'none'
  return visibleTasks.value.length ? 'cards' : 'caught-up'
})
watch(taskLayout, (layout) => {
  if (layout) lastTaskLayout.value = layout
})
const reservedTaskLayout = computed(() => (homeRequest.error ? 'none' : lastTaskLayout.value))

const artStore = computed(() => {
  const record = home.value ?? {}
  return {
    slug: storeSlug(record.store_name),
    category: record.store_category,
    country: record.country,
    codEnabled: record.cod_enabled,
    primaryColor: record.primary_color,
    look: lookFor(record.theme, record.theme_names ?? []),
  }
})

const needsStock = computed(() => home.value?.tasks.products && home.value.has_stock === false)
const nextStep = computed(() => {
  if (!home.value || isLive.value) return null
  if (needsStock.value) return { action: __('Review stock'), route: '/inventory' }
  return blockers.value[0]
})
const status = computed(() => {
  const base = describeStoreStatus(isLive.value, blockers.value.length)
  if (!nextStep.value) return base
  if (needsStock.value) return {
    ...base, label: __('No available stock'), headline: __('Check your published products'),
    subline: __('Add stock to take orders or publish a sold-out catalog.'),
  }
  return { ...base, headline: nextStep.value.key === 'products' ? __('Add your first product') : nextStep.value.title, subline: nextStep.value.description }
})

const publishOpen = ref(false)
const unpublishOpen = ref(false)
const storeName = computed(() => home.value?.store_name || __('your store'))
const publishWarning = computed(() => describePublishWarning(blockers.value))

async function setPublished(published, close) {
  if (!(await trySubmit(publishAction, { published: published ? 1 : 0 }))) return
  isStorefrontPublished.value = published
  close()
  homeRequest.reload()
  toast.success(published ? __('{0} is live', [storeName.value]) : __('Your store is private again'))
}

const publishActions = computed(() => {
  const publish = { label: blockers.value.length ? __('Publish anyway') : __('Publish store'), onClick: ({ close }) => setPublished(true, close) }
  if (!blockers.value.length) return [{ ...publish, variant: 'solid' }]
  return [{ label: __('Finish setup first'), variant: 'solid', onClick: ({ close }) => close() }, publish]
})

async function copyLink() {
  try {
    await navigator.clipboard.writeText(storeUrl.value)
    toast.success(__('Link copied'))
  } catch {
    toast.error(__('Could not copy the link'))
  }
}
</script>

<template>
  <AppPageHeader :title="__('Home')" />

  <PageBody width="wide">
    <Alert
      v-if="home?.gst_address_missing"
      class="mt-4"
      theme="amber"
      :title="__('Checkout is blocked')"
      :description="__('Add the business address for your GSTIN.')"
      :primary-action="{ label: __('Add address'), onClick: () => router.push('/settings/taxes') }"
    />
    <Alert
      v-else-if="home?.gst_setup_failed"
      class="mt-4"
      theme="amber"
      :title="__('Your GSTIN was not saved')"
      :description="__('Add it again to charge GST.')"
      :primary-action="{ label: __('Add GSTIN'), onClick: () => router.push('/settings/taxes') }"
    />
    <section class="flex flex-col gap-8 pt-2 sm:flex-row sm:items-center sm:gap-10">
      <Transition v-bind="entrance(0)">
        <div class="shrink-0">
          <StorefrontPreview :live="isLive" :url="storeUrl" :host="host" :image="previewImage" />
        </div>
      </Transition>

      <Transition v-bind="entrance(1)">
        <div class="min-w-0 flex-1">
          <!-- The loading block matches the copy and button layout so the fade swaps two blocks of one height. -->
          <Transition
            mode="out-in"
            enter-active-class="transition-opacity duration-200 ease-out-strong"
            enter-from-class="opacity-0"
            leave-active-class="transition-opacity duration-100 ease-out-strong"
            leave-to-class="opacity-0"
          >
            <div :key="home ? 'copy' : 'skeleton'" :aria-busy="!home">
              <div v-if="home && status.label" class="mb-2 flex items-center gap-2 text-sm text-ink-gray-7">
                <span class="size-2 rounded-full" :class="status.dot" />
                {{ status.label }}
              </div>
              <h1 class="text-3xl-semibold text-ink-gray-9">{{ status.headline }}</h1>
              <p v-if="home || isLive" class="mt-1.5 text-p-base text-ink-gray-6">{{ status.subline }}</p>
              <SkeletonText v-else class="mt-1.5 w-64 max-w-full text-p-base" />
              <div class="mt-4 flex flex-wrap items-center gap-2">
                <template v-if="isLive">
                  <Button size="md" :label="__('Copy link')" icon-left="lucide-copy" :disabled="!home" @click="copyLink" />
                  <Button
                    v-if="canPublish"
                    variant="ghost"
                    size="md"
                    :label="__('Make private')"
                    icon-left="lucide-lock"
                    :disabled="!home"
                    @click="unpublishOpen = true"
                  />
                </template>
                <template v-else>
                  <Button
                    v-if="nextStep?.onAction || nextStep?.route"
                    variant="solid"
                    size="md"
                    :label="nextStep.action"
                    :icon-left="nextStep.key === 'products' ? 'lucide-plus' : undefined"
                    :route="nextStep.route"
                    @click="nextStep.onAction?.()"
                  />
                  <Button
                    v-if="canPublish"
                    :variant="nextStep?.onAction || nextStep?.route ? 'subtle' : 'solid'"
                    size="md"
                    :label="__('Publish store')"
                    icon-left="lucide-rocket"
                    :disabled="!home"
                    @click="publishOpen = true"
                  />
                </template>
              </div>
              <!-- Reserve the footnote height when live so the centered hero copy never shifts. -->
              <p
                class="mt-2.5 flex items-center gap-1.5 text-sm text-ink-gray-5"
                :class="{ invisible: isLive }"
                :aria-hidden="isLive || undefined"
              >
                <span class="lucide-lock size-3.5 shrink-0" aria-hidden="true" />
                {{ canPublish ? __('Visitors see a coming-soon page.') : __('Ask a site admin to publish this store.') }}
              </p>
            </div>
          </Transition>
        </div>
      </Transition>
    </section>

    <Transition v-bind="entrance(2)">
      <div class="mt-10">
        <StoreOverview v-if="isLive">
          <template #after-stats>
            <!-- Held open in the shape the section last took while Home's read is in flight: the list arrived
                 after the stats and revenue card had drawn and pushed both down. A failed read (toasted) gives it up. -->
            <TaskListSkeleton
              v-if="!home && reservedTaskLayout !== 'none'"
              :caught-up="reservedTaskLayout === 'caught-up'"
              class="mt-10"
            />
            <section v-else-if="openTasks.length" class="mt-10">
              <TaskHeading
                :title="__('Grow your store')"
                :done="doneCount"
                :total="tasks.length"
                :dismissed-count="dismissedCount"
                @restore="restoreTasks"
              />
              <TaskList :tasks="visibleTasks" :store="artStore" @dismiss="dismissTask" />
            </section>
          </template>
        </StoreOverview>

        <section v-else-if="home">
          <TaskHeading
            :title="__('Set up your store')"
            :done="doneCount"
            :total="tasks.length"
            :dismissed-count="dismissedCount"
            @restore="restoreTasks"
          />
          <TaskList :tasks="visibleTasks" :store="artStore" @dismiss="dismissTask" />
        </section>

        <TaskListSkeleton v-else-if="!homeRequest.error" :caught-up="lastTaskLayout === 'caught-up'" />
      </div>
    </Transition>
  </PageBody>

  <ConnectAgentDialog v-if="arrival === 'onboarding' && isMcpSettingsAvailable" />

  <Dialog
    v-model:open="publishOpen"
    :title="publishWarning ? publishWarning.title : __('Publish {0}?', [storeName])"
    icon="lucide-rocket"
    :theme="publishWarning ? 'amber' : 'green'"
    :message="
      publishWarning
        ? publishWarning.message
        : __('Anyone with the link to {0} can browse and buy. You can make it private again any time.', [host])
    "
    :actions="publishActions"
  />

  <Dialog
    v-model:open="unpublishOpen"
    :title="__('Make your store private?')"
    icon="lucide-lock"
    theme="amber"
    :message="__('Visitors will see a coming-soon page and cannot place orders until you publish again.')"
    :actions="[{ label: __('Make private'), variant: 'solid', onClick: ({ close }) => setPublished(false, close) }]"
  />
</template>

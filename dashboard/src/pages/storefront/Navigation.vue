<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { Button, Skeleton, toast } from 'frappe-ui'
import { useRoute, useRouter } from 'vue-router'
import AppPageHeader from '../../components/AppPageHeader.vue'
import EmptyState from '../../components/EmptyState.vue'
import CreateMenuDialog from '../../components/storefront/CreateMenuDialog.vue'
import MenuHeaderActions from '../../components/storefront/MenuHeaderActions.vue'
import MenuList from '../../components/storefront/MenuList.vue'
import MenuPaneHeader from '../../components/storefront/MenuPaneHeader.vue'
import MenuTreeSkeleton from '../../components/storefront/MenuTreeSkeleton.vue'
import { errorMessage } from '../../data/errors'
import { MENU_TYPES, useMenuList } from '../../data/menuList'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'
import { pickDefaultMenu } from '../../utils/menuGroups'
import { usePageQuery } from '../../utils/pageWidth'
import { useCreateQuery } from '../../utils/useCreateQuery'

const route = useRoute()
const router = useRouter()
// Below this the list and the menu are two screens; from it up they share one.
const isSplit = usePageQuery('(min-width: 1024px)')
const { menus, loaded, loading, loadError, loadMenus } = useMenuList()
const { menuName } = useNavMenu()
const creating = ref(false)

const isMenuOpen = computed(() => route.name === 'StorefrontNavigationMenu')
const listFailed = computed(() => Boolean(loadError.value) && !menus.value.length)
const isEmpty = computed(() => loaded.value && !loadError.value && !menus.value.length)
const showList = computed(() => {
  if (isMenuOpen.value) return isSplit.value && !isEmpty.value
  return !listFailed.value && !isEmpty.value
})
const canRetry = computed(() => loadError.value?.type !== 'PermissionError')

// The list outlives the page, so a default is picked only from a fresh read of it.
const refreshed = ref(false)
onMounted(async () => {
  await loadMenus()
  refreshed.value = true
})

watch(
  () => {
    if (!isSplit.value || !refreshed.value || isMenuOpen.value || route.query.new) return null
    return pickDefaultMenu(menus.value, MENU_TYPES, menuName.value)?.name
  },
  (name) => name && router.replace(menuRoute(name)),
  { immediate: true },
)

function menuRoute(name) {
  return { name: 'StorefrontNavigationMenu', params: { menu: name } }
}

function createMenu() {
  creating.value = true
}

function onCreated(menu) {
  toast.success(__('"{0}" created', [menu.title]))
  loadMenus()
  router.push(menuRoute(menu.name))
}

useCreateQuery(createMenu)
</script>

<template>
  <AppPageHeader v-if="!isMenuOpen && !(isSplit && showList)" :title="__('Menus')">
    <template v-if="!isSplit && !isEmpty && !listFailed" #actions>
      <Button
        class="touch-target"
        :label="__('Create menu')"
        icon-left="lucide-plus"
        variant="solid"
        theme="gray"
        :disabled="!loaded"
        @click="createMenu"
      />
    </template>
  </AppPageHeader>

  <div class="flex min-h-full min-w-0 flex-1 sm:min-h-0 sm:overflow-hidden">
    <div v-if="showList" class="flex w-full shrink-0 flex-col sm:min-h-0 lg:w-52 lg:border-e xl:w-64">
      <MenuPaneHeader v-if="isSplit">
        <p class="min-w-0 flex-1 truncate text-base-medium text-ink-gray-7">{{ __('Menus') }}</p>
        <Button
          v-if="!listFailed"
          class="touch-target -me-1.5 shrink-0"
          icon="lucide-plus"
          variant="ghost"
          theme="gray"
          :label="__('Create menu')"
          :tooltip="__('Create menu')"
          :disabled="!loaded"
          @click="createMenu"
        />
      </MenuPaneHeader>

      <div v-if="listFailed" class="space-y-2 px-5 pt-4">
        <p class="text-p-sm text-ink-gray-7" role="alert">{{ __('Could not load menus') }}</p>
        <p v-if="errorMessage(loadError, '')" class="text-p-sm text-ink-gray-6">{{ errorMessage(loadError, '') }}</p>
        <Button
          v-if="canRetry"
          class="touch-target"
          :label="__('Try again')"
          variant="subtle"
          theme="gray"
          :loading="loading"
          @click="loadMenus"
        />
      </div>
      <MenuList
        v-else
        class="flex-1"
        :menus="menus"
        :loaded="loaded"
        :selected-name="isMenuOpen ? String(route.params.menu) : ''"
      />
    </div>

    <div v-if="isMenuOpen || isSplit || !showList" class="flex min-w-0 flex-1 flex-col">
      <router-view v-if="isMenuOpen" />

      <div v-else-if="listFailed" class="flex flex-1 items-center justify-center px-4">
        <EmptyState
          icon="lucide-triangle-alert"
          :title="__('Could not load menus')"
          :description="errorMessage(loadError, '')"
        >
          <template v-if="canRetry" #actions>
            <Button class="touch-target" :label="__('Try again')" variant="subtle" theme="gray" :loading="loading" @click="loadMenus" />
          </template>
        </EmptyState>
      </div>

      <div v-else-if="isEmpty" class="flex flex-1 items-center justify-center px-4">
        <EmptyState
          icon="lucide-list-tree"
          :title="__('No menus yet')"
          :description="__('Create one for your header or footer.')"
        >
          <template #actions>
            <Button
              class="touch-target"
              variant="solid"
              theme="gray"
              icon-left="lucide-plus"
              :label="__('Create menu')"
              @click="createMenu"
            />
          </template>
        </EmptyState>
      </div>

      <template v-else>
        <MenuPaneHeader>
          <div class="flex-1"><Skeleton class="h-5 w-28 rounded-4" /></div>
          <MenuHeaderActions loading />
        </MenuPaneHeader>
        <div class="[container-type:inline-size]">
          <div class="max-w-3xl px-5 pt-4"><MenuTreeSkeleton /></div>
        </div>
      </template>
    </div>
  </div>

  <CreateMenuDialog v-model:open="creating" @created="onCreated" />
</template>

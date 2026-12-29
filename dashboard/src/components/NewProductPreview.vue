<script setup>
/**
 * The storefront pages Add product will make, drawn as browser tabs: one tab per value of the
 * Group by option, and on each page the other options combined into the choices a shopper picks.
 */
import { computed, ref, useId, watch } from 'vue'
import { RadioGroupItem, RadioGroupRoot, TabsContent, TabsList, TabsRoot, TabsTrigger } from 'reka-ui'
import { useAdminRead } from '../data/api'
import { direction } from '../data/boot'
import { storeExamples } from '../data/categoryExamples'
import { symbolFor } from '../data/format'
import { pageChoiceCount, pageChoices, previewPages } from '../data/newProductPages'
import { pickedColors } from '../data/optionSizes'
import { PLACEHOLDER_ATTRIBUTE, hasPrice, newProductPageOption } from '../data/product'
import ProductPlaceholder from './ProductPlaceholder.vue'
import SwatchDot from './SwatchDot.vue'

const props = defineProps({
  title: { type: String, default: '' },
  price: { type: [Number, String], default: null },
  originalPrice: { type: [Number, String], default: null },
  collection: { type: String, default: '' },
  optionRows: { type: Array, required: true },
})

const emit = defineEmits(['update:price', 'update:originalPrice'])

const currencySymbol = symbolFor()
const editingOriginal = ref(false)
const showOriginal = computed(() => editingOriginal.value || hasPrice(props.originalPrice))
const typedPrice = (event) => (event.target.value === '' ? null : Number(event.target.value))

const pageOption = computed(() => newProductPageOption(props.optionRows))
const groupsPages = computed(() => pageOption.value.attribute !== PLACEHOLDER_ATTRIBUTE)
const pages = computed(() => previewPages(props.title || storeExamples.productTitle, props.optionRows))
const SHOWN_PAGES = 12
const shownPages = computed(() => pages.value.slice(0, SHOWN_PAGES))
const SHOWN_CHOICES = 8
const choices = computed(() => pageChoices(props.optionRows, SHOWN_CHOICES))
const totalChoices = computed(() => pageChoiceCount(props.optionRows))

const valuesRequest = useAdminRead('catalog.get_attribute_values', {
  params: () => ({ attribute: pageOption.value.attribute }),
  immediate: false,
  quiet: true,
})
const loadedValues = ref(null)
watch(
  () => groupsPages.value && pageOption.value.attribute,
  async (attribute, previous, onCleanup) => {
    loadedValues.value = null
    if (!attribute) return
    let current = true
    onCleanup(() => { current = false })
    const values = await valuesRequest.reload()
    if (current && !valuesRequest.error) loadedValues.value = { attribute, values: values ?? [] }
  },
  { immediate: true },
)
const swatches = computed(() => {
  const picked = Object.entries(pickedColors(pageOption.value)).map(([value, color]) => [value, { color }])
  if (loadedValues.value?.attribute !== pageOption.value.attribute) return Object.fromEntries(picked)
  const saved = loadedValues.value.values
    .filter((entry) => entry.color || entry.image)
    .map((entry) => [entry.value, { color: entry.color, image: entry.image }])
  return Object.fromEntries([...picked, ...saved])
})
const hasSwatches = computed(() => shownPages.value.some((page) => swatches.value[page.value]))

const activeKey = ref('')
const activePage = computed(() => shownPages.value.find((page) => page.key === activeKey.value) ?? shownPages.value[0])
const panelId = useId()
const tabStrip = ref(null)

watch(
  () => activePage.value.key,
  () => tabStrip.value?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' }),
  { flush: 'post' },
)

function scrollTabs(event) {
  if (Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return
  const strip = tabStrip.value
  const previous = strip.scrollLeft
  const unit = event.deltaMode === 1 ? strip.clientHeight : event.deltaMode === 2 ? strip.clientWidth : 1
  strip.scrollLeft += event.deltaY * unit * (direction === 'rtl' ? -1 : 1)
  if (strip.scrollLeft !== previous) event.preventDefault()
}

const shownChoices = computed(() => choices.value.combos)
const pickedChoice = ref('')
const activeChoice = computed(() =>
  choices.value.combos.includes(pickedChoice.value) ? pickedChoice.value : choices.value.combos[0],
)
</script>

<template>
  <TabsRoot
    :model-value="activePage.key"
    :dir="direction"
    class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base shadow-sm"
    :aria-label="__('Store preview')"
    role="region"
    @update:model-value="activeKey = $event"
  >
    <div class="bg-surface-gray-2 px-2 pt-2">
      <div class="flex items-end gap-1">
        <span class="flex shrink-0 gap-1 px-1.5 pb-3" aria-hidden="true">
          <span v-for="dot in 3" :key="dot" class="size-2 rounded-full bg-surface-gray-4" />
        </span>
        <!-- min-w-0 lets this flex child shrink below the tabs' combined width, so it can scroll. -->
        <div ref="tabStrip" class="preview-tabs min-w-0 flex-1 overflow-x-auto" @wheel="scrollTabs">
          <TabsList as-child :loop="true" :aria-label="__('Store pages')">
            <TransitionGroup
              tag="div"
              class="flex w-max items-end gap-0.5 px-0.5 pt-0.5"
              move-class="transition-transform duration-300 ease-out-strong motion-reduce:transition-none"
              enter-active-class="transition-[opacity,transform] duration-300 ease-out-strong motion-reduce:transition-opacity"
              enter-from-class="translate-y-2 opacity-0 motion-reduce:translate-y-0"
              leave-active-class="hidden"
            >
              <TabsTrigger v-for="page in shownPages" :key="page.key" :value="page.key" as-child>
                <button
                  type="button"
                  :aria-controls="panelId"
                  class="flex shrink-0 max-w-36 items-center gap-1.5 rounded-t-4 px-2.5 py-1.5 text-xs outline-none transition-colors focus-visible:focus-ring"
                  :class="page.key === activePage.key ? 'bg-surface-base text-ink-gray-8' : 'text-ink-gray-6 hover:bg-surface-gray-3'"
                  :title="page.title"
                >
                  <SwatchDot
                    v-if="swatches[page.value]"
                    :color="swatches[page.value].color"
                    :image="swatches[page.value].image"
                    size="xs"
                  />
                  <span v-else class="lucide-file size-3 shrink-0" aria-hidden="true" />
                  <span class="truncate">{{ page.value || page.title }}</span>
                </button>
              </TabsTrigger>
              <span
                v-if="pages.length > SHOWN_PAGES"
                key="__more__"
                class="shrink-0 px-2 py-1.5 text-xs text-ink-gray-5 tabular-nums"
              >
                +{{ pages.length - SHOWN_PAGES }}
              </span>
            </TransitionGroup>
          </TabsList>
        </div>
      </div>
    </div>

    <!-- One shared panel preserves radio focus when its page changes; every trigger controls this panel. -->
    <TabsContent
      :id="panelId"
      :value="activePage.key"
      class="grid grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] gap-4 p-4 outline-none focus-visible:focus-ring"
    >
      <ProductPlaceholder
        :title="title"
        :collection="collection"
        :color="swatches[activePage.value]?.color"
        :image="swatches[activePage.value]?.image"
        :label="activePage.value"
      />

      <div class="min-w-0 space-y-3">
        <div>
          <p class="break-words text-xl-semibold" :class="title.trim() ? 'text-ink-gray-9' : 'text-ink-gray-4'">
            {{ activePage.title }}
          </p>
          <p class="mt-1 flex flex-wrap items-baseline gap-x-2 tabular-nums">
            <label class="preview-price text-base text-ink-gray-8">
              {{ currencySymbol }}<input
                :value="price"
                type="number"
                inputmode="decimal"
                placeholder="0"
                :aria-label="showOriginal ? __('Discounted price') : __('Price')"
                @input="emit('update:price', typedPrice($event))"
              />
            </label>
            <label v-if="showOriginal" class="preview-price text-sm text-ink-gray-5 line-through">
              {{ currencySymbol }}<input
                :value="originalPrice"
                type="number"
                inputmode="decimal"
                placeholder="0"
                :aria-label="__('Price')"
                @focus="editingOriginal = true"
                @blur="editingOriginal = false"
                @input="emit('update:originalPrice', typedPrice($event))"
              />
            </label>
          </p>
        </div>

        <div v-if="groupsPages">
          <p class="text-xs text-ink-gray-6">
            {{ pageOption.attribute }}: <span class="text-ink-gray-8">{{ activePage.value }}</span>
          </p>
          <!-- Reka defers checking until a timer; selecting on focus also handles key presses released before it runs. -->
          <RadioGroupRoot
            :model-value="activePage.key"
            :dir="direction"
            :aria-label="pageOption.attribute"
            class="mt-1.5 flex flex-wrap gap-1.5"
            @update:model-value="activeKey = $event"
          >
            <RadioGroupItem
              v-for="page in shownPages"
              :key="page.key"
              :value="page.key"
              :aria-label="page.value"
              class="group flex outline-none transition-transform duration-150 active:scale-95"
              :class="hasSwatches ? 'rounded-full focus-visible:outline-none' : 'rounded-4 focus-visible:focus-ring'"
              @focus="activeKey = page.key"
            >
              <span
                v-if="hasSwatches"
                class="flex rounded-full border-[1.5px] p-[2px] transition-colors group-focus-visible:border-outline-gray-9"
                :class="page.key === activePage.key ? 'border-outline-gray-5' : 'border-transparent hover:border-outline-gray-2'"
              >
                <SwatchDot
                  :color="swatches[page.value]?.color"
                  :image="swatches[page.value]?.image"
                  :label="page.value"
                  size="md"
                />
              </span>
              <span
                v-else
                class="block rounded-4 border px-2 py-1.5 text-xs transition-colors"
                :class="page.key === activePage.key ? 'border-outline-gray-9 text-ink-gray-9' : 'border-outline-gray-2 text-ink-gray-7'"
              >
                {{ page.value }}
              </span>
            </RadioGroupItem>
          </RadioGroupRoot>
          <p v-if="pages.length > SHOWN_PAGES" class="mt-1.5 text-xs text-ink-gray-5 tabular-nums">
            {{ __('and {0} more', [pages.length - SHOWN_PAGES]) }}
          </p>
        </div>

        <div v-if="choices.combos.length">
          <p class="text-xs text-ink-gray-6">{{ choices.label }}</p>
          <RadioGroupRoot
            :model-value="activeChoice"
            :dir="direction"
            :aria-label="choices.label"
            class="mt-1.5 grid grid-cols-2 gap-1.5"
            @update:model-value="pickedChoice = $event"
          >
            <RadioGroupItem
              v-for="choice in shownChoices"
              :key="choice"
              :value="choice"
              class="truncate rounded-4 border px-2 py-1.5 text-start text-xs outline-none transition-[border-color,transform] duration-150 focus-visible:focus-ring active:scale-[0.97]"
              :class="choice === activeChoice ? 'border-outline-gray-9 text-ink-gray-9' : 'border-outline-gray-2 text-ink-gray-7 hover:border-outline-gray-3'"
              :title="choice"
              @focus="pickedChoice = choice"
            >
              {{ choice }}
            </RadioGroupItem>
          </RadioGroupRoot>
          <p v-if="totalChoices > SHOWN_CHOICES" class="mt-1.5 text-xs text-ink-gray-5 tabular-nums">
            {{ __('and {0} more', [totalChoices - SHOWN_CHOICES]) }}
          </p>
        </div>

        <div v-if="!groupsPages && !choices.combos.length" class="space-y-2 pt-1" aria-hidden="true">
          <div class="h-2 w-full rounded-full bg-surface-gray-2" />
          <div class="h-2 w-11/12 rounded-full bg-surface-gray-2" />
          <div class="h-2 w-3/5 rounded-full bg-surface-gray-2" />
        </div>

        <!-- A picture of the shopper's button, not one: the dialog's own primary stays the only call to action. -->
        <div class="flex h-8 select-none items-center justify-center rounded-4 bg-surface-gray-2 text-sm text-ink-gray-5" aria-hidden="true">
          {{ __('Add to cart') }}
        </div>
      </div>
    </TabsContent>
  </TabsRoot>
</template>

<style scoped>
.preview-price {
  @apply flex cursor-text items-baseline rounded-2 px-0.5 transition-colors hover:bg-surface-gray-2 focus-within:bg-surface-gray-2 focus-within:focus-ring;
}
.preview-price input {
  @apply min-w-[1ch] max-w-[12ch] border-0 bg-transparent p-0 text-inherit outline-none placeholder:text-ink-gray-4 focus:ring-0;
  font: inherit;
  text-decoration: inherit;
  field-sizing: content;
}
.preview-tabs {
  scrollbar-width: none;
}
.preview-tabs::-webkit-scrollbar {
  display: none;
}
</style>

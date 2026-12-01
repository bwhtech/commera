<script setup>
/**
 * The storefront pages Add product will make, drawn as browser tabs: one tab per value of the
 * Group by option, and on each page the other options combined into the choices a shopper picks.
 */
import { computed, ref, watch } from 'vue'
import { useAdminRead } from '../data/api'
import { storeExamples } from '../data/categoryExamples'
import { exactMoney } from '../data/formatter'
import { pageChoices, previewPages } from '../data/newProductPages'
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

const pageOption = computed(() => newProductPageOption(props.optionRows))
const groupsPages = computed(() => pageOption.value.attribute !== PLACEHOLDER_ATTRIBUTE)
const pages = computed(() => previewPages(props.title || storeExamples.productTitle, props.optionRows))
const choices = computed(() => pageChoices(props.optionRows))

const valuesRequest = useAdminRead('catalog.get_attribute_values', {
  params: () => ({ attribute: pageOption.value.attribute }),
  immediate: groupsPages.value,
  quiet: true,
})
watch(
  () => groupsPages.value && pageOption.value.attribute,
  (attribute) => attribute && valuesRequest.reload(),
)
const swatches = computed(() =>
  Object.fromEntries(
    (valuesRequest.data ?? [])
      .filter((entry) => entry.color || entry.image)
      .map((entry) => [entry.value, { color: entry.color, image: entry.image }]),
  ),
)
const hasSwatches = computed(() => pages.value.some((page) => swatches.value[page.value]))

const activeKey = ref('')
const activePage = computed(() => pages.value.find((page) => page.key === activeKey.value) ?? pages.value[0])
const SHOWN_CHOICES = 8
const shownChoices = computed(() => choices.value.combos.slice(0, SHOWN_CHOICES))
const pickedChoice = ref('')
const activeChoice = computed(() =>
  choices.value.combos.includes(pickedChoice.value) ? pickedChoice.value : choices.value.combos[0],
)
</script>

<template>
  <div class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base shadow-sm" :aria-label="__('Store preview')" role="region">
    <div class="bg-surface-gray-2 px-2 pt-2">
      <div role="tablist" :aria-label="__('Store pages')" class="flex min-w-0 items-end gap-1">
        <span class="flex shrink-0 gap-1 px-1.5 pb-3" aria-hidden="true">
          <span v-for="dot in 3" :key="dot" class="size-2 rounded-full bg-surface-gray-4" />
        </span>
        <TransitionGroup
          tag="div"
          class="flex min-w-0 items-end gap-0.5"
          move-class="transition-transform duration-300 ease-out-strong motion-reduce:transition-none"
          enter-active-class="transition-[opacity,transform] duration-300 ease-out-strong motion-reduce:transition-opacity"
          enter-from-class="translate-y-2 opacity-0 motion-reduce:translate-y-0"
          leave-active-class="hidden"
        >
          <button
            v-for="page in pages"
            :key="page.key"
            type="button"
            role="tab"
            :aria-selected="page.key === activePage.key"
            class="flex min-w-0 max-w-36 items-center gap-1.5 rounded-t-4 px-2.5 py-1.5 text-xs outline-none transition-colors focus-visible:focus-ring"
            :class="page.key === activePage.key ? 'bg-surface-base text-ink-gray-8' : 'text-ink-gray-6 hover:bg-surface-gray-3'"
            :title="page.title"
            @click="activeKey = page.key"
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
        </TransitionGroup>
      </div>
    </div>

    <div class="grid grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] gap-4 p-4">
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
          <p class="mt-1 flex flex-wrap items-baseline gap-x-2 text-base tabular-nums">
            <span :class="hasPrice(price) ? 'text-ink-gray-8' : 'text-ink-gray-4'">{{ exactMoney(hasPrice(price) ? price : 0) }}</span>
            <span v-if="hasPrice(originalPrice)" class="text-sm text-ink-gray-5 line-through">{{ exactMoney(originalPrice) }}</span>
          </p>
        </div>

        <div v-if="groupsPages">
          <p class="text-xs text-ink-gray-6">
            {{ pageOption.attribute }}: <span class="text-ink-gray-8">{{ activePage.value }}</span>
          </p>
          <div class="mt-1.5 flex flex-wrap gap-1.5">
            <button
              v-for="page in pages"
              :key="page.key"
              type="button"
              :aria-label="page.value"
              :aria-pressed="page.key === activePage.key"
              class="group flex outline-none transition-transform duration-150 active:scale-95"
              :class="hasSwatches ? 'rounded-full' : 'rounded-4 focus-visible:focus-ring'"
              @click="activeKey = page.key"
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
            </button>
          </div>
        </div>

        <div v-if="choices.combos.length">
          <p class="text-xs text-ink-gray-6">{{ choices.label }}</p>
          <div role="radiogroup" :aria-label="choices.label" class="mt-1.5 grid grid-cols-2 gap-1.5">
            <button
              v-for="choice in shownChoices"
              :key="choice"
              type="button"
              role="radio"
              :aria-checked="choice === activeChoice"
              class="truncate rounded-4 border px-2 py-1.5 text-start text-xs outline-none transition-[border-color,transform] duration-150 focus-visible:focus-ring active:scale-[0.97]"
              :class="choice === activeChoice ? 'border-outline-gray-9 text-ink-gray-9' : 'border-outline-gray-2 text-ink-gray-7 hover:border-outline-gray-3'"
              :title="choice"
              @click="pickedChoice = choice"
            >
              {{ choice }}
            </button>
          </div>
          <p v-if="choices.combos.length > SHOWN_CHOICES" class="mt-1.5 text-xs text-ink-gray-5 tabular-nums">
            {{ __('and {0} more', [choices.combos.length - SHOWN_CHOICES]) }}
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
    </div>
  </div>
</template>

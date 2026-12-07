import { computed, onScopeDispose, ref, watch } from 'vue'
import { createAdminCaller } from './adminCaller'
import { bootValue } from './boot.js'
import {
  buildCategoryIndex,
  findNamedCategory,
  findTitleCategory,
  findTitleChoices,
  getTitleWords,
  searchCategoryIndex,
  searchKey,
} from './categoryIndex.js'

const caller = createAdminCaller('catalog.')

let queue = Promise.resolve()
function call(method, params) {
  const result = queue.then(() => caller.call(method, params))
  queue = result
  return result
}

export const MIN_STORE_MATCHES = 5
const STORE_CATEGORY_LIMIT = 20
const OTHER_CATEGORY_LIMIT = 10
const SEARCH_DEBOUNCE_MS = 300

let storeCategoryIndex = null

async function fetchSlice(url) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: ${response.status}`)
  return (await response.json()).categories
}

export function loadStoreCategories() {
  storeCategoryIndex ??= Promise.allSettled(bootValue('category_slices', []).map(fetchSlice)).then((results) =>
    buildCategoryIndex(results.flatMap((result) => (result.status === 'fulfilled' ? result.value : []))),
  )
  return storeCategoryIndex
}

export async function searchStoreCategories(query, limit) {
  return searchCategoryIndex(await loadStoreCategories(), query, limit)
}

export async function searchOtherCategories(query) {
  const { verticals } = await loadStoreCategories()
  return (
    (await call('search_product_categories', {
      query,
      limit: OTHER_CATEGORY_LIMIT,
      excluded_verticals: verticals,
    })) ?? []
  )
}

export function useCategorySearch(searchText, isActive) {
  const storeResults = ref([])
  const otherResults = ref([])

  let debounceTimer = null
  let searchCount = 0

  async function search(text) {
    clearTimeout(debounceTimer)
    const searchNumber = ++searchCount
    const results = text.trim() ? await searchStoreCategories(text, STORE_CATEGORY_LIMIT) : []
    if (searchNumber !== searchCount) return
    storeResults.value = results
    if (!text.trim() || results.length >= MIN_STORE_MATCHES) {
      otherResults.value = []
      return
    }
    debounceTimer = setTimeout(async () => {
      const others = await searchOtherCategories(text)
      if (searchNumber === searchCount) otherResults.value = others
    }, SEARCH_DEBOUNCE_MS)
  }

  watch([isActive, searchText], ([active, text]) => active && search(text), { immediate: true })
  onScopeDispose(() => clearTimeout(debounceTimer))

  return { results: computed(() => [...storeResults.value, ...otherResults.value]) }
}

export async function findTitleStoreCategory(title) {
  const storeCategories = await loadStoreCategories()
  const storeMatch = findTitleCategory(storeCategories, title)
  if (storeMatch) return { category: storeMatch, choices: findTitleChoices(storeCategories, title) }
  const words = getTitleWords(title)
  const lastWord = words.at(-1)
  if (!lastWord) return { category: null, choices: [] }
  const otherMatches = (await call('search_product_categories', { query: lastWord, limit: OTHER_CATEGORY_LIMIT })) ?? []
  const [otherMatch] = otherMatches
  return otherMatch && searchKey(otherMatch.name).startsWith(lastWord)
    ? { category: { ...otherMatch, position: words.length - 1 }, choices: otherMatches }
    : { category: null, choices: [] }
}

export async function findCollectionCategory(name) {
  const storeMatch = findNamedCategory((await loadStoreCategories()).categories, name)
  if (storeMatch) return storeMatch
  const otherCategories = (await call('search_product_categories', { query: name, limit: OTHER_CATEGORY_LIMIT })) ?? []
  return findNamedCategory(otherCategories, name)
}

export async function getCategoryOptions(categoryId) {
  return (await call('get_option_suggestions', { product_type: categoryId })) ?? []
}

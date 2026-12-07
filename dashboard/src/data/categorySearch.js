import { ref, watch } from 'vue'
import { createAdminCaller } from './adminCaller'
import { bootValue } from './boot.js'
import {
  buildCategoryIndex,
  findNamedCategory,
  findTitleCategory,
  findTitleChoices,
  getAmericanKey,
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

const STORE_CATEGORY_LIMIT = 20
const OTHER_CATEGORY_LIMIT = 10

let storeCategoryIndex = null
const getBritishWords = () => bootValue('british_words', {})

async function fetchSlice(url) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: ${response.status}`)
  return (await response.json()).categories
}

export function loadStoreCategories() {
  storeCategoryIndex ??= Promise.allSettled(bootValue('category_slices', []).map(fetchSlice)).then((results) =>
    buildCategoryIndex(
      results.flatMap((result) => (result.status === 'fulfilled' ? result.value : [])),
      getBritishWords(),
    ),
  )
  return storeCategoryIndex
}

export async function searchStoreCategories(query, limit) {
  return searchCategoryIndex(await loadStoreCategories(), query, limit)
}

export function useCategorySearch(searchText, isActive) {
  const results = ref([])
  let searchCount = 0

  async function search(text) {
    const searchNumber = ++searchCount
    const found = text.trim() ? await searchStoreCategories(text, STORE_CATEGORY_LIMIT) : []
    if (searchNumber === searchCount) results.value = found
  }

  watch([isActive, searchText], ([active, text]) => active && search(text), { immediate: true })

  return { results }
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
  return otherMatch && searchKey(otherMatch.name).startsWith(getAmericanKey(lastWord, getBritishWords()))
    ? { category: { ...otherMatch, position: words.length - 1 }, choices: otherMatches }
    : { category: null, choices: [] }
}

export async function findCollectionCategory(name) {
  const storeMatch = findNamedCategory((await loadStoreCategories()).categories, name, getBritishWords())
  if (storeMatch) return storeMatch
  const otherCategories = (await call('search_product_categories', { query: name, limit: OTHER_CATEGORY_LIMIT })) ?? []
  return findNamedCategory(otherCategories, name, getBritishWords())
}

export async function getCategoryOptions(categoryId) {
  return (await call('get_option_suggestions', { product_type: categoryId })) ?? []
}

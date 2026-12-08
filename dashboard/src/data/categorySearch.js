import { ref, watch } from 'vue'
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
import { englishSpelling, storeSpelling } from './product.js'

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

async function fetchSlice(url) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: ${response.status}`)
  return (await response.json()).categories
}

const getFulfilled = (results, empty) => results.map((result) => (result.status === 'fulfilled' ? result.value : empty))

async function fetchStoreCategories() {
  const [rows, britishNames] = await Promise.all([
    Promise.allSettled(bootValue('category_slices', []).map(fetchSlice)),
    Promise.allSettled(bootValue('british_category_slices', []).map(fetchSlice)),
  ])
  return buildCategoryIndex(
    getFulfilled(rows, []).flat(),
    Object.assign({}, ...getFulfilled(britishNames, {})),
    storeSpelling,
  )
}

export function loadStoreCategories() {
  storeCategoryIndex ??= fetchStoreCategories()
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
  const otherMatches = (await searchOtherCategories(lastWord)) ?? []
  const [otherMatch] = otherMatches
  return otherMatch && searchKey(otherMatch.name).startsWith(lastWord)
    ? { category: { ...otherMatch, position: words.length - 1 }, choices: otherMatches }
    : { category: null, choices: [] }
}

export async function findCollectionCategory(name) {
  const { categories } = await loadStoreCategories()
  const storeMatch = findNamedCategory(categories, name, englishSpelling, storeSpelling)
  if (storeMatch) return storeMatch
  return findNamedCategory((await searchOtherCategories(name)) ?? [], name, englishSpelling, storeSpelling)
}

const searchOtherCategories = (query) =>
  call('search_product_categories', { query, limit: OTHER_CATEGORY_LIMIT, spelling: storeSpelling })

export async function getCategoryOptions(categoryId, spelling = storeSpelling) {
  return (await call('get_option_suggestions', { product_type: categoryId, spelling })) ?? []
}

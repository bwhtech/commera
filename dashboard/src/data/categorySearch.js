import { createAdminCaller } from './adminCaller'
import { bootValue } from './boot.js'
import {
  buildCategoryIndex,
  findNamedCategory,
  findTitleCategory,
  findTitleChoices,
  getTitleWords,
  searchKey,
} from './categoryIndex.js'

const caller = createAdminCaller('catalog.')

const TAXONOMY_PREFIX = 'gid://shopify/TaxonomyCategory/'

const getTaxonomyValue = (categoryId) => `${TAXONOMY_PREFIX}${categoryId}`

export const getTaxonomyId = (value) => (value?.startsWith(TAXONOMY_PREFIX) ? value.slice(TAXONOMY_PREFIX.length) : '')

let queue = Promise.resolve()
function call(method, params) {
  const result = queue.then(() => caller.call(method, params))
  queue = result
  return result
}

const OTHER_CATEGORY_LIMIT = 10

let storeCategoryIndex = null

async function fetchSlice(url) {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${url}: ${response.status}`)
  return (await response.json()).categories
}

export function loadStoreCategories() {
  storeCategoryIndex ??= Promise.allSettled(bootValue('category_slices', []).map(fetchSlice)).then((results) =>
    buildCategoryIndex(
      results.flatMap((result) => (result.status === 'fulfilled' ? result.value : [])),
      bootValue('american_words', {}),
    ),
  )
  return storeCategoryIndex
}

async function findTitleStoreCategory(title) {
  const storeCategories = await loadStoreCategories()
  const storeMatch = findTitleCategory(storeCategories, title)
  if (storeMatch) return { category: storeMatch, choices: findTitleChoices(storeCategories, title) }
  const words = getTitleWords(title)
  const typedWord = words.at(-1)
  if (!typedWord) return { category: null, choices: [] }
  const { americanWords } = storeCategories
  const lastWord = Object.hasOwn(americanWords, typedWord) ? searchKey(americanWords[typedWord]) : typedWord
  const otherMatches = (await call('search_product_categories', { query: lastWord, limit: OTHER_CATEGORY_LIMIT })) ?? []
  const [otherMatch] = otherMatches
  return otherMatch && searchKey(otherMatch.name).startsWith(lastWord)
    ? { category: { ...otherMatch, position: words.length - 1 }, choices: otherMatches }
    : { category: null, choices: [] }
}

const SUGGESTION_LIMIT = 3

export async function findSuggestedCategories(title) {
  const { category, choices } = await findTitleStoreCategory(title)
  if (!category) return []
  const categories = [category, ...choices.filter((choice) => choice.id !== category.id)]
  return categories.slice(0, SUGGESTION_LIMIT).map(({ id, name, path }) => ({
    value: getTaxonomyValue(id),
    name,
    parent: path?.split(' > ').at(-2) ?? '',
  }))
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

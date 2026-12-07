const NON_ALPHANUMERIC = /[^0-9a-z]+/g

export function searchKey(text) {
  return text.toLowerCase().replace(NON_ALPHANUMERIC, '')
}

export function getVertical(categoryId) {
  return categoryId.split('-')[0]
}

export function getAmericanKey(key, britishWords) {
  if (Object.hasOwn(britishWords, key)) return britishWords[key]
  const singular = key.slice(0, -1)
  return key.endsWith('s') && Object.hasOwn(britishWords, singular) ? `${britishWords[singular]}s` : key
}

const getAmericanWords = (text, britishWords) => getWords(text).map((word) => getAmericanKey(word, britishWords))

export function buildCategoryIndex(rows, britishWords = {}) {
  const categoriesById = new Map()
  for (const [id, name, parent] of rows) {
    const parentCategory = categoriesById.get(parent)
    const path = parentCategory ? `${parentCategory.path} > ${name}` : name
    categoriesById.set(id, {
      id,
      name,
      path,
      level: parentCategory ? parentCategory.level + 1 : 0,
      searchName: searchKey(name),
      searchPath: searchKey(path),
    })
  }
  const categories = [...categoriesById.values()]
  return {
    categories,
    verticals: [...new Set(categories.map((category) => getVertical(category.id)))],
    britishWords,
  }
}

function getRank(searchName, queryKey) {
  if (searchName === queryKey) return 0
  if (searchName.startsWith(queryKey)) return 1
  if (searchName.includes(queryKey)) return 2
  return 3
}

function compareMatches(first, second) {
  return (
    first.rank - second.rank ||
    first.category.level - second.category.level ||
    first.category.name.length - second.category.name.length ||
    (first.category.path < second.category.path ? -1 : first.category.path > second.category.path ? 1 : 0)
  )
}

const getSummary = ({ id, name, path }) => ({ id, name, path })

function getRankedMatches(categoryIndex, query) {
  const terms = getAmericanWords(query, categoryIndex.britishWords)
  if (!terms.length) return []
  const queryKey = terms.join('')

  const matches = []
  for (const category of categoryIndex.categories) {
    if (terms.every((term) => category.searchPath.includes(term))) {
      matches.push({ rank: getRank(category.searchName, queryKey), category })
    }
  }
  return matches.sort(compareMatches)
}

export function searchCategoryIndex(categoryIndex, query, limit) {
  return getRankedMatches(categoryIndex, query)
    .slice(0, limit)
    .map(({ category }) => getSummary(category))
}

const MIN_WORD_LENGTH = 3
const getWords = (text) => text.trim().split(/\s+/).map(searchKey).filter(Boolean)
const isSameWord = (first, second) =>
  [first, `${first}s`, `${first}es`].includes(second) || [`${second}s`, `${second}es`].includes(first)

export function findTitleCategory(categoryIndex, title) {
  const words = getTitleWords(title)
  let best = null
  words.forEach((word, position) => {
    const top = getRankedMatches(categoryIndex, word)[0]
    if (!top || top.rank > 1) return
    if (!best || top.rank < best.rank || (top.rank === best.rank && position > best.position)) {
      best = { rank: top.rank, position, category: top.category }
    }
  })
  return best ? { ...getSummary(best.category), position: best.position } : null
}

export const getTitleWords = (title) => getWords(title).filter((word) => word.length >= MIN_WORD_LENGTH)

export function findTitleChoices(categoryIndex, title) {
  const best = findTitleCategory(categoryIndex, title)
  if (!best) return []
  const word = getTitleWords(title)[best.position]
  const stem = word.endsWith('s') ? word.slice(0, -1) : word
  return getRankedMatches(categoryIndex, stem).map(({ category }) => getSummary(category))
}

export function getCollectionPosition(collection, title) {
  const collectionWords = getWords(collection)
  return getTitleWords(title).findLastIndex((titleWord) => collectionWords.some((word) => isSameWord(word, titleWord)))
}

export function findTitleCollection(collections, title) {
  const titleWords = getWords(title)
  return (
    collections.find((collection) => {
      const words = getWords(collection)
      return words.length > 0 && words.every((word) => titleWords.some((titleWord) => isSameWord(word, titleWord)))
    }) ?? ''
  )
}

export function findNamedCategory(categories, name, britishWords = {}) {
  const words = getAmericanWords(name, britishWords)
  if (!words.length) return null
  const nameKey = words.join('')
  const matches = categories.filter((category) => {
    const categoryWords = getWords(category.name)
    return words.every((word) => categoryWords.some((categoryWord) => isSameWord(word, categoryWord)))
  })
  matches.sort(
    (first, second) =>
      Number(searchKey(first.name) !== nameKey) - Number(searchKey(second.name) !== nameKey) ||
      getWords(first.name).length - getWords(second.name).length ||
      (first.level ?? 0) - (second.level ?? 0) ||
      first.name.length - second.name.length,
  )
  return matches[0] ? getSummary(matches[0]) : null
}

const SHELF_LEVEL = 3
export function getShelfName({ path }) {
  const names = path.split(' > ')
  return names[Math.min(names.length - 1, SHELF_LEVEL)]
}

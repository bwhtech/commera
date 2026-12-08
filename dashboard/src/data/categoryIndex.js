import { AMERICAN_SPELLING, BRITISH_SPELLING } from './spelling.js'

const NON_ALPHANUMERIC = /[^0-9a-z]+/g

export function searchKey(text) {
  return text.toLowerCase().replace(NON_ALPHANUMERIC, '')
}

export function getVertical(categoryId) {
  return categoryId.split('-')[0]
}

export function buildCategoryIndex(rows, britishNames = {}, spelling = AMERICAN_SPELLING) {
  const categoriesById = new Map()
  for (const [id, name, parent] of rows) {
    const parentCategory = categoriesById.get(parent)
    const path = parentCategory ? `${parentCategory.path} > ${name}` : name
    const britishName = Object.hasOwn(britishNames, id) ? britishNames[id] : name
    const britishPath = parentCategory ? `${parentCategory.britishPath} > ${britishName}` : britishName
    categoriesById.set(id, {
      id,
      name,
      path,
      britishName,
      britishPath,
      level: parentCategory ? parentCategory.level + 1 : 0,
      searchName: searchKey(name),
      searchPath: searchKey(path),
      britishSearchName: searchKey(britishName),
      britishSearchPath: searchKey(britishPath),
    })
  }
  const categories = [...categoriesById.values()]
  return { categories, verticals: [...new Set(categories.map((category) => getVertical(category.id)))], spelling }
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
    first.summary.name.length - second.summary.name.length ||
    (first.summary.path < second.summary.path ? -1 : first.summary.path > second.summary.path ? 1 : 0)
  )
}

export function getSummary(category, spelling = AMERICAN_SPELLING) {
  if (!category.britishName) return { id: category.id, name: category.name, path: category.path, spelling: category.spelling }
  return spelling === BRITISH_SPELLING
    ? { id: category.id, name: category.britishName, path: category.britishPath, spelling }
    : { id: category.id, name: category.name, path: category.path, spelling: AMERICAN_SPELLING }
}

function getSpellingRank(searchName, searchPath, terms, queryKey) {
  return terms.every((term) => searchPath.includes(term)) ? getRank(searchName, queryKey) : null
}

function getRankedMatches(categoryIndex, query) {
  const terms = getWords(query)
  if (!terms.length) return []
  const queryKey = terms.join('')

  const matches = []
  for (const category of categoryIndex.categories) {
    const americanRank = getSpellingRank(category.searchName, category.searchPath, terms, queryKey)
    const britishRank =
      category.britishPath === category.path
        ? americanRank
        : getSpellingRank(category.britishSearchName, category.britishSearchPath, terms, queryKey)
    if (americanRank === null && britishRank === null) continue
    const ranks = { [AMERICAN_SPELLING]: americanRank ?? Infinity, [BRITISH_SPELLING]: britishRank ?? Infinity }
    const rank = Math.min(...Object.values(ranks))
    const spelling =
      ranks[categoryIndex.spelling] === rank
        ? categoryIndex.spelling
        : Object.keys(ranks).find((each) => ranks[each] === rank)
    matches.push({ rank, category, summary: getSummary(category, spelling) })
  }
  return matches.sort(compareMatches)
}

export function searchCategoryIndex(categoryIndex, query, limit) {
  return getRankedMatches(categoryIndex, query)
    .slice(0, limit)
    .map(({ summary }) => summary)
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
      best = { rank: top.rank, position, summary: top.summary }
    }
  })
  return best ? { ...best.summary, position: best.position } : null
}

export const getTitleWords = (title) => getWords(title).filter((word) => word.length >= MIN_WORD_LENGTH)

export function findTitleChoices(categoryIndex, title) {
  const best = findTitleCategory(categoryIndex, title)
  if (!best) return []
  const word = getTitleWords(title)[best.position]
  const stem = word.endsWith('s') ? word.slice(0, -1) : word
  return getRankedMatches(categoryIndex, stem).map(({ summary }) => summary)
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

export function findNamedCategory(categories, name, spelling = null, defaultSpelling = AMERICAN_SPELLING) {
  const words = getWords(spelling ? spelling.fold(name) : name)
  if (!words.length) return null
  const nameKey = words.join('')
  const getFoldedWords = (category) => getWords(spelling ? spelling.fold(category.name) : category.name)
  const matches = categories.filter((category) => {
    const categoryWords = getFoldedWords(category)
    return words.every((word) => categoryWords.some((categoryWord) => isSameWord(word, categoryWord)))
  })
  matches.sort(
    (first, second) =>
      Number(getFoldedWords(first).join('') !== nameKey) - Number(getFoldedWords(second).join('') !== nameKey) ||
      getFoldedWords(first).length - getFoldedWords(second).length ||
      (first.level ?? 0) - (second.level ?? 0) ||
      first.name.length - second.name.length,
  )
  return matches[0] ? getSummary(matches[0], spelling?.spellingOf(name) ?? defaultSpelling) : null
}

const SHELF_LEVEL = 3
export function getShelfName({ path }) {
  const names = path.split(' > ')
  return names[Math.min(names.length - 1, SHELF_LEVEL)]
}

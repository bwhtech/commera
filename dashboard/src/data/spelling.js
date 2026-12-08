export const AMERICAN_SPELLING = 'en-US'
export const BRITISH_SPELLING = 'en-GB'

const escapeWord = (word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

function getWordPattern(words) {
  const alternatives = Object.keys(words)
    .sort((first, second) => second.length - first.length)
    .map(escapeWord)
    .join('|')
  return alternatives ? new RegExp(`(?<![A-Za-z])(?:${alternatives})(?![A-Za-z])`, 'gi') : null
}

function matchCase(word, replacement) {
  if (word.length > 1 && word === word.toUpperCase()) return replacement.toUpperCase()
  if (word[0] === word[0].toUpperCase()) return replacement[0].toUpperCase() + replacement.slice(1)
  return replacement
}

function respell(text, words, pattern) {
  return pattern ? text.replace(pattern, (word) => matchCase(word, words[word.toLowerCase()])) : text
}

export function createSpelling(americanToBritish) {
  const britishToAmerican = Object.fromEntries(
    Object.entries(americanToBritish).map(([american, british]) => [british, american]),
  )
  const toBritish = getWordPattern(americanToBritish)
  const toAmerican = getWordPattern(britishToAmerican)
  const isWritten = (text, pattern) => Boolean(pattern) && new RegExp(pattern.source, 'i').test(text)

  return {
    toSpelling: (text, spelling) =>
      spelling === BRITISH_SPELLING
        ? respell(text, americanToBritish, toBritish)
        : respell(text, britishToAmerican, toAmerican),
    fold: (text) => respell(text.trim(), britishToAmerican, toAmerican).toLowerCase(),
    spellingOf: (text) => {
      if (isWritten(text, toAmerican)) return BRITISH_SPELLING
      if (isWritten(text, toBritish)) return AMERICAN_SPELLING
      return null
    },
  }
}

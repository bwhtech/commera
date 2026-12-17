const WIDTH_QUERY = /^(not all and )?((?:\((?:min|max)-width:\s*[\d.]+px\)(?: and )?)+)$/

export default function pageWidthQueries() {
  return {
    postcssPlugin: 'page-width-queries',
    OnceExit(root) {
      root.walkAtRules('media', (rule) => {
        const match = rule.params.match(WIDTH_QUERY)
        if (!match) return
        const [, isNegated, condition] = match
        rule.name = 'container'
        rule.params = `page ${isNegated ? `(not (${condition}))` : condition}`
      })
    },
  }
}
pageWidthQueries.postcss = true

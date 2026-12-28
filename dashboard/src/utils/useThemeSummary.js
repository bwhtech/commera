import { computed } from 'vue'
import { useColorScheme } from 'frappe-ui'
import { __ } from '../data/translation'

export function useThemeSummary(getTheme) {
  const { resolvedColorScheme } = useColorScheme()

  const isBuilder = computed(() => getTheme().theme_type === 'Builder')
  const isClassic = computed(() => getTheme().theme_type !== 'Sections' && !isBuilder.value)
  const summary = computed(() => {
    const { description, source } = getTheme()
    if (isBuilder.value) return __('Built with Frappe Builder · {0}', [source])
    return description || (source === 'Commera' ? '' : source)
  })
  const editorRoute = computed(() =>
    getTheme().theme_type === 'Sections' ? { name: 'StorefrontThemeEditor', params: { theme: getTheme().name } } : null,
  )
  const detailRoute = computed(() => ({ name: 'StorefrontThemeDetail', params: { name: getTheme().name } }))
  const thumbnail = computed(() => {
    const { thumbnail, thumbnail_dark: thumbnailDark } = getTheme()
    return resolvedColorScheme.value === 'dark' && thumbnailDark ? thumbnailDark : thumbnail
  })

  return { isBuilder, isClassic, summary, editorRoute, detailRoute, thumbnail }
}

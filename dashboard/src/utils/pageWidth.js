import { computed, ref, toValue } from 'vue'

const WIDTH_QUERY = /^\((min|max)-width: ([\d.]+)px\)$/

let pageWidth

function usePageWidth() {
  if (!pageWidth) {
    const page = document.documentElement
    const read = () => page.getBoundingClientRect().width
    pageWidth = ref(read())
    new ResizeObserver(() => (pageWidth.value = read())).observe(page)
  }
  return pageWidth
}

export function usePageQuery(query) {
  const width = usePageWidth()
  return computed(() => {
    const [, bound, pixels] = toValue(query).match(WIDTH_QUERY)
    return bound === 'min' ? width.value >= Number(pixels) : width.value <= Number(pixels)
  })
}

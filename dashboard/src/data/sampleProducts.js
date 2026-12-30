import { ref } from 'vue'
import { toast } from 'frappe-ui'
import { askConfirm } from '../utils/confirmDialog'
import { useAdminAction, trySubmit } from './api'
import { __ } from './translation'

export const loadSampleProductsAction = useAdminAction('sample_products.load_sample_products')
export const removeSampleProductsAction = useAdminAction('sample_products.remove_sample_products')

export const sampleProductsChanged = ref(0)

export async function loadSampleProducts() {
  if (loadSampleProductsAction.loading) return
  if (!(await trySubmit(loadSampleProductsAction))) return
  sampleProductsChanged.value += 1
  const count = loadSampleProductsAction.data.created.length
  toast.success(count === 1 ? __('1 demo product added') : __('{0} demo products added', [count]), {
    description:
      count === 1
        ? __('Remove it from Products when you add your own.')
        : __('Remove them from Products when you add your own.'),
  })
}

export async function confirmRemoveSampleProducts() {
  const confirmed = await askConfirm({
    title: __('Remove demo products?'),
    message: __('This deletes only the demo products. Your own products stay as they are.'),
    confirmLabel: __('Remove'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed || removeSampleProductsAction.loading) return
  if (!(await trySubmit(removeSampleProductsAction))) return
  sampleProductsChanged.value += 1
  const { removed, kept } = removeSampleProductsAction.data
  if (kept.length) {
    const message =
      removed.length === 1
        ? kept.length === 1
          ? __('1 demo product removed. 1 kept because it has orders or views')
          : __('1 demo product removed. {0} kept because they have orders or views', [kept.length])
        : kept.length === 1
          ? __('{0} demo products removed. 1 kept because it has orders or views', [removed.length])
          : __('{0} demo products removed. {1} kept because they have orders or views', [removed.length, kept.length])
    toast.warning(message)
    return
  }
  toast.success(__('Demo products removed'))
}

import { toast } from 'frappe-ui'
import { trySubmit, useAdminAction } from './api'
import { PLACEHOLDER_OPTION } from './product'
import { __ } from './translation'

// Puts files already on the server on one option. `getVariant` returns the option.
export function useAddVariantPhotos(getVariant) {
  const addAction = useAdminAction('catalog.add_product_images')

  async function attachPhotos(fileUrls) {
    return trySubmit(addAction, { style_attribute_variant: getVariant().name, file_urls: fileUrls })
  }

  async function addPhotos(fileUrls) {
    const added = await attachPhotos(fileUrls)
    if (added) toast.success(addedMessage(getVariant().option, fileUrls.length))
    return added
  }

  return { addAction, attachPhotos, addPhotos }
}

export function addPhotosLabel(count) {
  if (!count) return __('Add photos')
  return count === 1 ? __('Add 1 photo') : __('Add {0} photos', [count])
}

function addedMessage(option, count) {
  if (option === PLACEHOLDER_OPTION) return count === 1 ? __('1 photo added') : __('{0} photos added', [count])
  return count === 1 ? __('1 photo added to {0}', [option]) : __('{0} photos added to {1}', [count, option])
}

import { trySubmit, useAdminAction } from './api'

const deleteAction = useAdminAction('catalog.delete_product')
const restockLevelAction = useAdminAction('catalog.set_restock_level')

export const deleteProduct = (itemTemplate) => trySubmit(deleteAction, { item_template: itemTemplate })

// Every size of the product, or only `itemCodes`.
export const setProductRestockLevel = (itemTemplate, level, itemCodes) =>
  trySubmit(restockLevelAction, { item_template: itemTemplate, level, item_codes: itemCodes })

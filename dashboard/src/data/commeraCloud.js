import { createAdminCaller } from './adminCaller'

// Not data/cloudBilling.js, which reads the hosting plan of a Frappe Cloud site.
export const cloudActions = createAdminCaller('cloud.')

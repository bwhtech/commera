import { createAdminCaller } from './adminCaller'

export * from '../components/automations/automationView'

export const automationActions = createAdminCaller('automations.')

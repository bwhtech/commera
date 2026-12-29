import { createAdminCaller } from './adminCaller'

export const userActions = createAdminCaller('users.')

export const personName = (person) => person.full_name || person.email || person.name

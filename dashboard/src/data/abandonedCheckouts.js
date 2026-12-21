import { createAdminCaller } from './adminCaller'
import { __ } from './translation'

export const abandonedCheckoutActions = createAdminCaller('abandoned_checkouts.')

export const RECOVERY_AUDIENCE_OPTIONS = [
  { label: __('Email subscribers'), value: 'Email Subscribers' },
  { label: __('Anyone at checkout'), value: 'Anyone' },
]

export const RECOVERY_DELAY_OPTIONS = [
  { label: __('1 hour'), value: '1' },
  { label: __('6 hours'), value: '6' },
  { label: __('10 hours (recommended)'), value: '10' },
  { label: __('24 hours'), value: '24' },
]

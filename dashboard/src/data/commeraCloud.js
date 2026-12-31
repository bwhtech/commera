import { dialog, toast } from 'frappe-ui'
import { createAdminCaller } from './adminCaller'
import { __ } from './translation'

// Not data/cloudBilling.js, which reads the hosting plan of a Frappe Cloud site.
export const cloudActions = createAdminCaller('cloud.')

// A Frappe Cloud store connects again on its own, so there is nothing to disconnect.
export const canDisconnect = (connection) => connection.can_manage && !connection.on_frappe_cloud

export function confirmDisconnect(onDisconnected) {
  dialog.danger({
    title: __('Disconnect from Commera Cloud?'),
    message: __('Your phone stops getting order alerts. You can connect again with the same email.'),
    confirmLabel: __('Disconnect'),
    onConfirm: async () => {
      const { error } = await cloudActions.attempt('disconnect_store')
      if (error) return
      toast.success(__('Store disconnected'))
      onDisconnected()
    },
  })
}

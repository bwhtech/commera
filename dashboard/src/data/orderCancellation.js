import { __ } from './translation.js'

export function describeCancellation(cancellation, money) {
  const { gateway_refund: gateway, manual_refund: manual, gift_card_refund: giftCard } = cancellation
  const sentences = []
  if (cancellation.fully_refunded) {
    sentences.push(__('This cannot be undone. This order is already refunded in full, so no more money goes back.'))
  } else if (!gateway && !manual && !giftCard) {
    sentences.push(__('This cannot be undone. No payment has been collected for this order.'))
  } else {
    sentences.push(__('This cannot be undone.'))
  }
  if (gateway) sentences.push(__('{0} will be refunded to the original payment method.', [money(gateway)]))
  if (manual) {
    sentences.push(
      __('Return {0} to the customer yourself first. Cancelling only records that refund and does not send the money.', [
        money(manual),
      ]),
    )
  }
  if (giftCard) sentences.push(__('{0} will go back to the gift card balance.', [money(giftCard)]))
  if (cancellation.disables_gift_cards) {
    sentences.push(__('Any gift cards bought in this order will be disabled.'))
  }
  return sentences.join(' ')
}

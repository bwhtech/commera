---
name: gift-cards
description: Issues and manages gift cards in a Commera store - single cards, bulk batches, gift card products, balances, freezing, expiry, resending the email, outstanding liability, breakage income, and gift card settings. Use when the user asks about gift cards, gift vouchers, store credit on a card, or what the store owes on unused cards.
---

# Gift cards

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it.

A gift card is money the store owes, never a discount. The card is a `Commera Gift Card`, its history is `Commera Gift Card Transaction`, and an amount reserved by a checkout is a `Commera Gift Card Hold`.

## Rules

- Never `create`, `update`, or `delete` these records, or `Commera Gift Card Settings`, with the generic record tools. It breaks the balance and the accounts.
- The full code is shown **once**, in the answer to `gift_cards.issue_gift_card`. Give it to the user then. Later reads return only `masked_code` and `last_characters`. Never guess a code.
- Gift card codes are bearer money. Never repeat, copy, or include any code from earlier in the conversation in another record, email, customer note, or public reply.
- Never guess a value, a customer, or an expiry date. Ask.

## Read

| Task | API |
|---|---|
| Cards, counts, and total liability | `gift_cards.get_gift_cards(tab, search, start, page_length, sort_by, sort_order, customer, source, currency)` |
| One card with its balance and history | `gift_cards.get_gift_card(name)` |
| Settings, accounts, and limits | `gift_cards.get_gift_card_settings()` |
| Progress of a bulk batch | `gift_cards.get_bulk_gift_card_job(job_token)` |
| Cards whose balance can become income | `gift_cards.preview_breakage(as_of_date, gift_cards)` |

## Write

| Task | API |
|---|---|
| Issue a card | `gift_cards.issue_gift_card(initial_value, currency, code, customer, purchaser_email, expires_on, note, send_to_recipient, recipient_name, recipient_email, recipient_message, send_on)` |
| Change the expiry, note, or unsent recipient details | `gift_cards.update_gift_card(name, expires_on, customer, note, send_to_recipient, recipient_name, recipient_email, recipient_message, send_on)` |
| Add or take balance | `gift_cards.credit_gift_card(name, amount, note, idempotency_key)`, `gift_cards.debit_gift_card(name, amount, note, idempotency_key)` |
| Pause and resume | `gift_cards.freeze_gift_card(name, reason)`, `gift_cards.unfreeze_gift_card(name)` |
| Disable for good | `gift_cards.disable_gift_card(name, reason, recognize_breakage)` |
| Send the email again | `gift_cards.resend_notification(name, target)`. `target` is recipient or customer. |
| Sell gift cards in the store | `gift_cards.create_gift_card_product(title, denominations, category, collections, description, expiry_days, publish, gst_hsn_code)`. Leave `gst_hsn_code` out to use the category's code, or `999799`. Tell an Indian seller to check it with their accountant |
| Change the amounts a gift card product sells | `catalog.save_product_options(item_template, options=[{"attribute": "Denomination", "values": ["500", "2500"]}])` with every amount to keep. Its prices cannot be edited: each variant sells for its amount |
| Settings | `gift_cards.save_gift_card_settings(enabled, default_expiry_policy, default_expiry_value, default_expiry_unit, max_issue_amount, max_cards_per_order, liability_account, promotional_expense_account, breakage_income_account)` with only what changes |
| Book unused balances as income | `gift_cards.recognize_breakage(gift_cards, as_of_date, note)` |

- **Lost or stolen card**: freeze it. Disabling cannot be undone, so do it only when the user says so.
- **Breakage** posts to the accounts and sets the balances to zero. Show `preview_breakage` first, and tell the user to check with their accountant.

## Many cards at once

1. `gift_cards.bulk_issue_gift_cards(mode, count, initial_value, currency, code_prefix, expires_on, note, csv_content, request_key)`. `mode` is generate or import. Send a new unique `request_key` for each batch. To retry, send the same key and the same values, so no extra cards are made.
2. More than 50 cards run in the background. Follow the `job_token`.
3. Direct the user to download the CSV from `/commera/gift-cards` rather than calling `gift_cards.download_bulk_gift_card_csv(download_token)` unless the user explicitly asks you to fetch it, because it places full bearer codes in the conversation transcript for 1 hour. If you call it, never repeat or copy those codes into any other record, email, or public reply.
4. When the user confirms that they saved the file, `gift_cards.confirm_bulk_gift_card_csv_download(download_token)` clears the codes on the server for good.

Links: `/commera/gift-cards`, `/commera/gift-cards/<name>`, `/commera/settings/gift-cards`.

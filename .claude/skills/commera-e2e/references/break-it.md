# Break the happy path

For each covered PR, choose the attacks below that reach the changed code. Before you assert, predict the result from the code and cite the `path:line`.

## Attacks

| Attack | How | What must hold |
|---|---|---|
| State changes between steps | While the shopper is on Payment, the admin API changes the price or stock, or disables the code | Pay is refused with the real reason, the total updates, and no order is placed at the old values |
| Two tabs or two actors | Two contexts act on the same cart, order, code or return within ~100 ms | One Sales Order, one Delivery Note, one return, one `order_placed` event |
| Back, reload, direct URL | `page.goBack()` after an order, reload the confirmation page 3 times, `goto('/cart/checkout')` with an empty cart | No second order, no endless spinner, a clear message |
| API past the UI | Call the whitelisted method with qty `-2`, `0`, `"1.5"`, `101`, or a missing argument | Refused with a clear message. The UI limit holds on the server too |
| Hidden failure | Hold or fake a response with `page.route` so it errors | The page shows the real reason, not a generic "payment failed" |
| Limits | Exactly the cap, cap + 1, exactly at a threshold, one paisa each side | The message names the limit. Money boundaries go to "Needs a decision" |
| Escaping | HTML and quotes in names and addresses | Literal text on the page, in the dashboard and in the queued email (`Email Queue.message` has no `<img`) |

Assert side effects through `Api.for(context)`: row counts, docstatus, totals and events. A toast
alone proves nothing.

## Worst-case data

Use `example.com` and `.test` domains only.

| Field | Values | Breaks |
|---|---|---|
| Name | `Venkata Lakshmi Narasimha Satyanarayana Subrahmanya` / `Ramachandran-Krishnamurthy Bhattacharya Chakravarthy Iyer` | Derived names past 140 characters (`"Shop Billing Address - " + party`) |
| Name | `نور الهدى` / `عبد الرحمن`, `श्रीनिवास` / `त्रिपाठी`, `Jo` with no last name, `Seán <b>O'Brien</b>` / `🦊 Fox` | RTL, combining marks, optional fields, escaping, emoji initials |
| Email | `bartholomew.fitzgerald+orders@northwind-industries-holdings.example.com` | Plus-addressing, unbreakable row width |
| Address line 1 | A real long Indian address of 190, 240 and 241 characters | Address Data is 240, and checkout inputs have no `maxlength` |
| Landmark, pincode | `Opp. "Shiv Sagar" & Sons, 2nd gali`, ` 400 001 ` | Quotes and ampersand, a spaced pincode |
| Phone | `+91 98200 12345`, `٠٥٠١٢٣٤٥٦٧`, `098200-12345 ext 12` | Frappe's phone check allows ASCII digits only, up to 20 characters |
| Product | A 120-character title with colour `Midnight Navy Blue Heather` and size `XXL-Tall` | The 140-character limit once suffixes are added |
| Price | `0.01`, `99.995`, `1299.50`, `249999.00`, and the import strings `1.299,00`, `₹1,299` | Precision, rounding and separators |
| Quantity | 1, 3 (partial return), the line cap, stock + 1 | Plurals, caps and stock limits |
| Discount | A single-use code in two browsers. A 10% code on 3 × ₹333.33 | Races and per-line rounding (needs a decision) |
| Screen | 320 px wide, Arabic RTL | Overflow, totals cut off, trailing actions on the wrong side |

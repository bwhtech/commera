<div align="center" markdown="1">

<a href="https://commera.app"><img src="website/public/assets/commera-social.png" alt="Commera: open-source commerce with inventory and accounting built in" width="100%"></a>

<h1>Commera</h1>

**The open-source ecommerce platform with inventory and accounting built in**

[![Latest release](https://img.shields.io/github/v/release/bwhtech/commera?color=ff771e)](https://github.com/bwhtech/commera/releases)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](license.txt)
[![Built on ERPNext](https://img.shields.io/badge/built%20on-ERPNext-0089ff)](https://github.com/frappe/erpnext)

[**View demo store**](https://demo.commera.app) · [**Try the dashboard**](https://demo.commera.app/demo) · [Website](https://commera.app) · [Docs](https://docs.bwh.tech/commera) · [Changelog](https://commera.app/changelog/)

</div>

Build your storefront and take orders in one place. Every sale updates your stock and books, so you can skip the spreadsheets.

- **Everything in one place.** Your storefront, orders, inventory, accounting, and customer records work from the same data.
- **Free to self-host.** No per-user fees. Give each teammate their own login at no extra cost.
- **Local payments and shipping.** Get paid and ship with providers your customers already know.
- **Ready for AI.** Run your store with the built-in agent, or connect Claude and ChatGPT.
- **Yours to change.** Build your own themes and plugins, or edit the source.

Moving from Shopify? [See how Commera compares](https://commera.app/vs-shopify/).

## Make your store your own

Start with the built-in **Commera Standard** theme. Shape every page, from your home page to your product listings, then preview on desktop and mobile. You can also describe what you sell and get a first draft to edit in [Frappe Builder](https://github.com/frappe/builder).

<img alt="The theme editor with Commera Standard open on a product listing" src="website/public/assets/landing/shots/editor.webp" width="100%">

<table>
	<tr>
		<td width="50%" valign="top">
			<img alt="A product with photos and variants for two colours" src="website/public/assets/landing/shots/products.webp">
			<p><b>Sophisticated listing, made simple</b><br>Add photos, prices, and sizes to one listing instead of creating a separate one for every colour.</p>
		</td>
		<td width="50%" valign="top">
			<img alt="The same product on the storefront in the Commera Standard theme" src="website/public/assets/landing/shots/product-page.webp">
			<p><b>Ready for shoppers</b><br>Commera builds the product page for you. Shoppers can pick a colour, check the photo, and choose their size.</p>
		</td>
	</tr>
</table>

## Get paid with local providers

Turn on as many as you need from the dashboard. Each one keeps its own keys.

<table>
	<tr>
		<td width="33%" align="center" valign="top"><img src=".github/logos/stripe.svg" alt="Stripe" width="180"><br>Cards and wallets, worldwide</td>
		<td width="33%" align="center" valign="top"><img src=".github/logos/razorpay.svg" alt="Razorpay" width="180"><br>Cards, UPI, netbanking, and wallets in India</td>
		<td width="33%" align="center" valign="top"><img src=".github/logos/telr.svg" alt="Telr" width="180"><br>Cards and local methods across the GCC</td>
	</tr>
	<tr>
		<td align="center" valign="top"><img src=".github/logos/tabby.svg" alt="Tabby" width="180"><br>Four-part instalments in the Middle East</td>
		<td align="center" valign="top"><img src=".github/logos/mpesa.svg" alt="M-Pesa" width="180"><br>Mobile money</td>
		<td align="center" valign="middle"><b>Cash on delivery</b><br>With an optional fee that you can waive on larger orders</td>
	</tr>
</table>

## Ship with the carriers you use

Show live carrier rates at checkout, print labels, and track every package.

<table>
	<tr>
		<td width="33%" align="center" valign="top"><img src=".github/logos/shiprocket.svg" alt="Shiprocket" width="180"><br>Rates, labels, and pincode checks for India</td>
		<td width="33%" align="center" valign="top"><img src=".github/logos/aftership.svg" alt="AfterShip" width="180"><br>Labels and tracking across carriers worldwide</td>
		<td width="33%" align="center" valign="middle"><b>Your own delivery</b><br>Set your own delivery options, or offer store pickup</td>
	</tr>
</table>

Need your local bank or regional courier? [Build a plugin](https://docs.bwh.tech/commera/build-a-plugin/overview).

## Know what to ship next

See what's paid, what's packed, and what's still waiting to go. When a customer asks "Where's my order?" you can track each parcel right from the order.

<table>
	<tr>
		<td width="50%" valign="top">
			<img alt="An order split into three packages with tracking and payment details" src="website/public/assets/landing/shots/orders.webp">
			<p><b>Order management</b><br>Send one order in several packages and follow each one. <a href="https://commera.app/features/order-fulfilment/">Learn more</a></p>
		</td>
		<td width="50%" valign="top">
			<img alt="Stock by variant with committed, available, and on-hand quantities" src="website/public/assets/landing/shots/inventory.webp">
			<p><b>Inventory by variant</b><br>Before promising the last item to a customer, check how many are already reserved. <a href="https://commera.app/features/inventory-management/">Learn more</a></p>
		</td>
	</tr>
	<tr>
		<td width="50%" valign="top">
			<img alt="Revenue report with orders, average order value, and refunds" src="website/public/assets/landing/shots/revenue.webp">
			<p><b>Revenue report</b><br>Compare sales, average order value, and refunds. Trace payments back to invoices in your books.</p>
		</td>
		<td width="50%" valign="top">
			<img alt="Discount codes and automatic offers with usage and status" src="website/public/assets/landing/shots/discounts.webp">
			<p><b>Coupons and discounts</b><br>Run codes, automatic discounts, Buy X Get Y, and free shipping. Try each offer in the Test Cart before it goes live.</p>
		</td>
	</tr>
</table>

## Built for AI agents

<table>
	<tr>
		<td width="42%" valign="top">
			<img alt="Flow lists five orders that still need to ship and what is holding each one" src="website/public/assets/landing/flow/rec/ship-poster.webp">
		</td>
		<td width="58%" valign="top">
			<p><b>Flow, the agent in your dashboard</b><br>Ask in plain words. Flow reads your stock, orders, and sales and shows each step. It asks for your approval before it changes anything.</p>
			<p><b>MCP server, out of the box</b><br>Connect Claude, ChatGPT, or any other MCP client. Each teammate signs in with their own account and keeps their existing permissions.</p>
			<p><img src=".github/logos/claude.svg" alt="Claude" width="130"> <img src=".github/logos/chatgpt.svg" alt="ChatGPT" width="130"></p>
			<p><b>WebMCP on your storefront</b><br>A shopper's AI assistant can find a size that's in stock and add it to the cart.</p>
			<p><a href="https://commera.app/features/ai-agents/">Learn more about AI agents</a></p>
		</td>
	</tr>
</table>

## Included with every store

Skip the extra plugin subscriptions. These come built in:

| Feature | What you get |
|---|---|
| **Sell globally** | Prices and currencies per country, translated pages, and right-to-left layouts |
| **Analytics** | See where shoppers come from and where they leave checkout, or connect Google Analytics 4 and Meta Pixel |
| **Guest checkout** | Sign-in with an email code and order links that shoppers can track |
| **Returns and refunds** | Log return reasons, refund in part, and restock returned items |
| **Customer emails** | Customise and test order updates and back-in-stock alerts |
| **Product reviews** | Collect star ratings and approve them in one click |
| **Search and wishlists** | Search as you type, filters, size charts, and shareable cart links |
| **SEO and Google Shopping** | Sitemaps, social cards, `llms.txt`, and a Google Merchant feed |
| **Signed webhooks** | Automatic retries, delivery logs, and replay |

## Powered by ERPNext

Commera runs on [ERPNext](https://github.com/frappe/erpnext), so your stock and books stay in step with your store.

- **Accounting and tax:** Close the books without retyping orders. Your accountant can trace each invoice, tax amount, and payment. [Learn more](https://commera.app/features/accounting/)
- **Inventory:** See what's on hand at each warehouse and trace every delivery, return, and transfer.
- **Manufacturing:** Plan materials and track work orders without moving your store.
- **Customer support:** Add [Frappe Helpdesk](https://frappe.io/helpdesk) and answer questions with the order beside the message.

## Get started

### Managed hosting

The quickest way to open your store. The hosting provider looks after the server and backups. Plans start at $25 a month.

**[Start your store](https://dashboard.frappe.io/r/b97f2b75c8?product=commera&utm_source=github)** · [Compare plans](https://frappe.io/cloud/pricing) · [Book a setup call](https://cal.com/rl0007/commera-onboarding)

### Self-hosting

You need a [bench](https://github.com/frappe/bench) on Frappe 16.65 or later.

```bash
bench get-app erpnext --branch version-16
bench get-app builder
bench get-app https://github.com/bwhtech/commera --branch version-16
bench --site your.site install-app erpnext builder commera
bench --site your.site migrate
```

The last step adds the storefront themes. Then open `/commera` on your site and follow the [setup guide](https://docs.bwh.tech/commera/set-up-your-store/welcome).

<details>
<summary><b>Moving from Frappe Webshop</b></summary>

Installing Commera on a site that runs [Webshop](https://github.com/frappe/webshop) switches off Webshop and its Payments app right away, so the shop is offline until you publish your Commera store. Your data stays. Bring it across from Products → Import → Webshop. To avoid the downtime, set Commera up on a copy of the site first.

</details>

## Build on Commera

- [Build a theme](https://docs.bwh.tech/commera/build-a-theme/overview) with your own pages, layouts, and styles
- [Build a plugin](https://docs.bwh.tech/commera/build-a-plugin/overview) to add pages, order actions, payment gateways, or carriers
- [Read the plugin reference](https://docs.bwh.tech/commera/plugin-reference/hooks) for hooks, events, and the SDK

Commera is built with [Frappe Framework](https://github.com/frappe/frappe) and [ERPNext](https://github.com/frappe/erpnext). The storefront uses Jinja, [Tailwind CSS](https://tailwindcss.com), and [Alpine.js](https://alpinejs.dev). The dashboard uses [Vue 3](https://vuejs.org) and [Frappe UI](https://github.com/frappe/frappe-ui).

Found a bug or have an idea? [Open an issue](https://github.com/bwhtech/commera/issues).

## About BWH Tech

<a href="https://bwh.tech"><img src=".github/built-at-bwh.svg" alt="Built at BWH" height="28"></a>

Commera is developed and maintained by BWH Tech, a tech company based in Jagdalpur, Chhattisgarh, specializing in Frappe customizations and consulting.

#### License

[AGPL-3.0](license.txt). Provider names and logos belong to their respective owners.

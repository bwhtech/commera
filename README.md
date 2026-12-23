<div align="center" markdown="1">

<img src="commera/public/images/commera.svg" alt="Commera logo" width="80" />
<h1>Commera</h1>

**Open-source ecommerce with inventory and accounting built in**

<a href="https://bwh.tech"><img src=".github/built-at-bwh.svg" alt="Built at BWH" height="28" /></a>

[Website](https://commera.app) · [Demo store](https://demo.commera.app) · [Demo dashboard](https://demo.commera.app/demo) · [Docs](https://docs.bwh.tech/commera) · [Changelog](https://commera.app/changelog/)

<img width="1402" alt="The Commera theme editor with the Commera Standard theme open on a product listing" src="website/public/assets/landing/shots/editor.webp">

</div>

Launch your online store with Commera. Take payments, ship orders, and keep inventory and accounting up to date with every sale. It runs on [ERPNext](https://github.com/frappe/erpnext), so your stock and books are always in step with your store.

Commera is free to self-host, with no per-user fees. If you don't want to manage a server, [start on managed hosting](https://dashboard.frappe.io/r/b97f2b75c8?product=commera&utm_source=github).

### Storefront and themes

- Add photos, prices, and sizes to one listing instead of creating one for every colour
- Edit every page in the theme editor and preview it on desktop and mobile
- Start with the built-in Commera Standard theme, or [build your own](https://docs.bwh.tech/commera/build-a-theme/overview)
- Describe the store you want and get a first draft to edit in [Frappe Builder](https://github.com/frappe/builder)

<img width="1402" alt="A product page in the Commera Standard theme with colour and size options" src="website/public/assets/landing/shots/product-page.webp">

### Orders and shipping

- See what's paid, what's packed, and what still needs to ship
- Split an order into several packages and track each one
- Show live carrier rates at checkout and print labels with **Shiprocket** and **AfterShip**
- Let shoppers collect orders from a warehouse or shop

[More about order fulfilment](https://commera.app/features/order-fulfilment/)

<img width="1402" alt="An order split into three packages, with tracking and payment details" src="website/public/assets/landing/shots/orders.webp">

### Payments

- **Stripe**: cards and wallets, worldwide
- **Razorpay**: cards, UPI, netbanking, and wallets in India
- **Telr**: cards and local methods across the GCC
- **Tabby**: pay in four instalments in the Middle East
- **M-Pesa**: mobile money
- **Cash on delivery**: with an optional fee

To connect a local bank or courier, [build a plugin](https://docs.bwh.tech/commera/build-a-plugin/overview).

### Merchant dashboard

- Compare sales with last month and see how many orders are waiting
- Check stock by variant, including what's already reserved
- Follow shoppers from first visit to purchase, or connect Google Analytics 4 and Meta Pixel
- Manage products, collections, customers, menus, and reviews in one place

<img width="1402" alt="The Commera dashboard showing revenue and recent orders" src="website/public/assets/landing/shots/dashboard.webp">

### AI agents

- Ask Flow, the agent in your dashboard, about stock, orders, and sales. It asks before it changes anything.
- Connect Claude, ChatGPT, or another MCP client to your store
- Let a shopper's AI assistant find a product and add it to the cart with WebMCP

[More about AI agents](https://commera.app/features/ai-agents/)

### Included with every store

- Discount codes, automatic discounts, Buy X Get Y, and free shipping
- Prices per country, translated pages, and right-to-left layouts
- Guest checkout, wishlists, search, and filters
- Returns and partial refunds
- Product reviews and back-in-stock emails
- Sitemaps, social cards, `llms.txt`, and a Google Merchant feed
- Signed webhooks with retries and delivery logs

<img width="1402" alt="Discount codes and automatic offers with their usage and status" src="website/public/assets/landing/shots/discounts.webp">

### Accounting and inventory

ERPNext does the back-office work. Trace each invoice, tax amount, and payment in your [accounts](https://commera.app/features/accounting/), and each delivery, return, and transfer in your [stock ledger](https://commera.app/features/inventory-management/). Add manufacturing or [Helpdesk](https://frappe.io/helpdesk) when you need them.

### Installation

You need a bench on Frappe 16.65 or later.

```bash
bench get-app erpnext --branch version-16
bench get-app builder
bench get-app https://github.com/bwhtech/commera --branch version-16
bench --site your.site install-app erpnext builder commera
bench --site your.site migrate
```

The last step adds the storefront themes. Then open `/commera` on your site and follow the [setup guide](https://docs.bwh.tech/commera/set-up-your-store/welcome).

#### Moving from Frappe Webshop

Installing Commera on a site that runs [Webshop](https://github.com/frappe/webshop) switches off Webshop and its Payments app right away, so the shop is offline until you publish your Commera store. Your data stays. Bring it across from Products → Import → Webshop. To avoid the downtime, set Commera up on a copy of the site first.

### Support

Found a bug or have a question? [Open an issue](https://github.com/bwhtech/commera/issues). For help setting up or moving your store, [book a call](https://cal.com/rl0007/commera-onboarding).

## About BWH Tech

Commera is developed and maintained by BWH Tech, a tech company based in Jagdalpur, Chhattisgarh, specializing in Frappe customizations and consulting.

#### License

[AGPL-3.0](license.txt)

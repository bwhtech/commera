---
name: markets-languages
description: Sets up selling in other countries, currencies, and languages in a Commera store - markets with their own prices and tax, storefront languages, and translating products, pages, menus and collections. Use when the user asks to sell abroad, show another currency, add a language such as Arabic or Hindi, or translate the store.
---

# Markets and languages

A market is a group of countries with its own price list, currency, and languages. The primary market is the store itself and covers every other country.

APIs are `commera.api.admin.` + the name, called with `call_api`. Reads run at once. Each write asks the user to approve it.

## Languages

`storefront_languages.get_storefront_languages()`, then `storefront_languages.add_storefront_language(language, published)`, `storefront_languages.set_storefront_language_published(language, published)`, `storefront_languages.set_default_storefront_language(language)`, `storefront_languages.remove_storefront_language(language)`. `language` is a code such as ar or hi.

Add a language with `published` 0, translate, then publish. Text with no translation shows in the default language.

The default language holds the source text. Changing it does not translate anything, so warn the user first.

## Translate

| Task | API |
|---|---|
| What is left, by type | `translations.get_overview()` |
| Records with their text | `translations.get_items(language, resource, to_do=1, cursor)` |
| Save | `translations.save_translations(language, translations)` |

- `resource` is a `type` from the overview: product, collection, page, menu, footer_link, and so on. Start with menu, collection, and product. Shoppers see those first.
- `translations` is `[{"resource": "product", "name": "<record>", "field": "<field>", "value": "<text>"}]`, at most 500. An empty value removes a translation.
- Each batch: read a page, translate it, show a few samples, save, then go on with `next_cursor`. The user approves each batch.
- Translate for shoppers, not word for word. Keep HTML tags, `{placeholders}`, brand names, sizes, and numbers as they are. Do not change links.
- Say that these are machine translations, and that a native speaker should read the main pages before they go live.

## Markets

`markets.get_markets()`, `markets.get_market_choices()`, then:

- `markets.create_market(market_name, countries, languages, default_language, sale_price_list, compare_at_price_list, tax_template, enabled)`
- `markets.update_market(handle, ...)` with only what changes, `markets.delete_market(handle)`

1. The price list decides the currency. Pick one from `price_lists` in the market's currency. When there is none, the user must make one in ERPNext. Do not use a list in another currency.
2. Check the price list holds prices: read `Item Price` with `{"price_list": ""}`. Products without a price cannot be bought there. The user fills the list in ERPNext.
3. `countries` are country names from the choices. A country can be in one market only. `languages` must be published.
4. Create it with `enabled` 0, check delivery for that country with `delivery_options.preview_delivery(country, subtotal)`, then turn it on.

An answer with `field` and `message` means nothing was saved. Fix that field.

The primary market cannot be changed here. Its prices and languages are the store's own settings.

Links: `/commera/settings/markets`, `/commera/settings/languages`, `/commera/storefront/translations`.

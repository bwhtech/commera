"""Seeds three distinct, art-directed Frappe Builder storefront themes for demo.commera.cloud."""

from __future__ import annotations

import frappe

from commera.builder_themes import recipe_markup as markup
from commera.builder_themes.checks import check_page
from commera.builder_themes.pages import HOME, PRODUCT_DETAIL, PRODUCT_LISTING, get_theme_pages
from commera.builder_themes.theme import HEAD_HTML, create_builder_theme
from commera.demo.catalog_data import IMG_ROOT

THEME_SPECS = (
	{
		"name": "Atelier Editorial",
		"slug": "atelier",
		"fonts_url": "https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,500;0,600;1,400&family=DM+Sans:wght@400;500;600&display=swap",
		"heading_font": "'Cormorant Garamond', Georgia, serif",
		"body_font": "'DM Sans', Inter, sans-serif",
		"bg": "#FAF6F1",
		"surface": "#F2EBE1",
		"ink": "#1C1917",
		"muted": "#6E655D",
		"accent": "#A84A2F",
		"accent_ink": "#FAF6F1",
		"line": "rgba(28, 25, 23, 0.12)",
		"radius": "14px",
		"pill_radius": "999px",
		"hero_image": f"{IMG_ROOT}/hero-main.webp",
		"hero_title": "Woven slowly in India, worn for decades.",
		"hero_copy": "Small-batch handloom linen, Pondicherry stoneware, and single-estate harvests from our Bengaluru studio.",
		"story_image": f"{IMG_ROOT}/story-atelier.webp",
		"story_title": "Crafted with honest provenance & clear GST billing.",
		"story_copy": "Every Kora & Loom piece carries its artisan origin, 8-digit HSN code, and seamless retail or wholesale fulfillment.",
	},
	{
		"name": "Obsidian Studio",
		"slug": "obsidian",
		"fonts_url": "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600;700&display=swap",
		"heading_font": "'Space Grotesk', Inter, sans-serif",
		"body_font": "'Inter', -apple-system, sans-serif",
		"bg": "#0D0E10",
		"surface": "#16181C",
		"ink": "#F4F3EF",
		"muted": "#9E9B93",
		"accent": "#D4AF6A",
		"accent_ink": "#0D0E10",
		"line": "rgba(244, 243, 239, 0.14)",
		"radius": "6px",
		"pill_radius": "6px",
		"hero_image": f"{IMG_ROOT}/hero-dark.webp",
		"hero_title": "Architectural objects in leather, basalt & brass.",
		"hero_copy": "High-contrast studio gallery showcasing vegetable-tanned totes, matte slate ceramics, and forged espresso tools.",
		"story_image": f"{IMG_ROOT}/wholesale-showroom.webp",
		"story_title": "Built for hospitality lounges & concept boutiques.",
		"story_copy": "Toggle Wholesale mode in the floating bar below to inspect live trade pricing, PO capture, and custom quotes.",
	},
	{
		"name": "Botanical Craft",
		"slug": "botanical",
		"fonts_url": "https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600&family=Plus+Jakarta+Sans:wght@400;500;600&display=swap",
		"heading_font": "'Fraunces', Georgia, serif",
		"body_font": "'Plus Jakarta Sans', Inter, sans-serif",
		"bg": "#F3F6F1",
		"surface": "#E6EDE3",
		"ink": "#192B20",
		"muted": "#53685A",
		"accent": "#2E5B40",
		"accent_ink": "#F3F6F1",
		"line": "rgba(25, 43, 32, 0.13)",
		"radius": "20px",
		"pill_radius": "999px",
		"hero_image": f"{IMG_ROOT}/hero-botanical.webp",
		"hero_title": "Quiet rituals for home, table & skin.",
		"hero_copy": "Cold-pressed Mysore sandalwood oils, first-flush Darjeeling teas, and organic khadi textiles bathed in morning light.",
		"story_image": f"{IMG_ROOT}/story-atelier.webp",
		"story_title": "From Chikmagalur estates to your doorstep.",
		"story_copy": "Transparent India GST slabs (5% / 12% / 18%), free shipping over ₹1,999, and Indiranagar studio pickup.",
	},
)


def seed_demo_builder_themes():
	"""Create and publish all three custom Frappe Builder themes, validating every page's bindings."""
	for spec in THEME_SPECS:
		_build_single_theme(spec)


def _theme_head_html(spec: dict) -> str:
	slug = spec["slug"]
	return (
		f"{HEAD_HTML}\n"
		'<link rel="preconnect" href="https://fonts.googleapis.com">\n'
		'<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
		f'<link rel="stylesheet" href="{spec["fonts_url"]}">\n'
		"<style>\n"
		f"body{{margin:0;background:{spec['bg']};color:{spec['ink']};font-family:{spec['body_font']};-webkit-font-smoothing:antialiased;padding-bottom:84px;}}\n"
		f"h1,h2,h3{{font-family:{spec['heading_font']};letter-spacing:-0.02em;}}\n"
		f"[data-commera-size][aria-pressed='true']{{background:{spec['accent']}!important;color:{spec['accent_ink']}!important;border-color:{spec['accent']}!important;}}\n"
		f"[data-commera-active='True']{{background:{spec['accent']}!important;color:{spec['accent_ink']}!important;border-color:{spec['accent']}!important;}}\n"
		f"a[data-theme-{slug}-card] img{{transition:transform 320ms cubic-bezier(0.23,1,0.32,1);}}\n"
		f"a[data-theme-{slug}-card]:hover img{{transform:scale(1.03);}}\n"
		"</style>"
	)


def _fill_theme_tokens(raw: str, spec: dict) -> str:
	"""Apply theme-specific design tokens over Commera's recipe placeholders."""
	replacements = {
		"%pill%": (
			f"{{display:inline-flex;align-items:center;gap:6px;padding:8px 16px;"
			f"border:1px solid {spec['line']};border-radius:{spec['pill_radius']};"
			f"font-size:14px;text-decoration:none;color:{spec['ink']}}} :hover{{border-color:{spec['accent']}}}"
		),
		"%button%": (
			f"{{display:inline-flex;align-items:center;justify-content:center;padding:13px 26px;"
			f"border:1px solid {spec['accent']};border-radius:{spec['pill_radius']};"
			f"background-color:{spec['accent']};color:{spec['accent_ink']};font:inherit;"
			f"font-weight:600;text-decoration:none;cursor:pointer}} :hover{{opacity:.9}} :disabled{{opacity:.4;cursor:not-allowed}}"
		),
		"%button2%": (
			f"{{display:inline-flex;align-items:center;justify-content:center;padding:13px 26px;"
			f"border:1px solid {spec['line']};border-radius:{spec['pill_radius']};"
			f"background-color:transparent;color:{spec['ink']};font:inherit;"
			f"font-weight:600;text-decoration:none;cursor:pointer}} :hover{{border-color:{spec['accent']}}}"
		),
		"%section%": (
			"{max-width:1240px;margin:0 auto;padding:64px 28px;display:flex;flex-direction:column;gap:28px} "
			"m{padding:40px 16px;gap:20px}"
		),
		"%line%": spec["line"],
		"%tint%": spec["surface"],
		"%link%": f"text-decoration:none;color:{spec['ink']}",
		"%muted%": f"color:{spec['muted']}",
		"background-color:CanvasText;color:Canvas": f"background-color:{spec['accent']};color:{spec['accent_ink']}",
		"background-color:Canvas;color:CanvasText": f"background-color:{spec['bg']};color:{spec['ink']}",
		"border-radius:12px": f"border-radius:{spec['radius']}",
		"border-radius:16px": f"border-radius:{spec['radius']}",
	}
	out = raw
	for key, val in replacements.items():
		out = out.replace(key, val)
	return out.strip("\n")


def _build_header_markup(spec: dict) -> str:
	return f"""
header {{border-bottom:1px solid {spec['line']}}} // Header
  div {{max-width:1240px;margin:0 auto;padding:15px 28px;display:flex;align-items:center;gap:20px}} m{{padding:12px 16px;flex-wrap:wrap;gap:12px}}
    a bind(href=commera.shop.home_url) {{display:flex;align-items:center;gap:10px;font-family:{spec['heading_font']};font-size:21px;font-weight:600;letter-spacing:-0.01em;white-space:nowrap;flex-shrink:0;%link%}} // Shop name
      img bind(src=commera.shop.logo alt=commera.shop.name) if(commera.shop.logo) {{height:28px;width:28px;border-radius:7px}}
      span bind(text=commera.shop.name)
    nav [aria-label=Main] repeat(commera.menu) {{display:flex;flex-wrap:nowrap;align-items:center;gap:18px;flex:1;justify-content:center;font-size:14px;white-space:nowrap}} m{{order:3;flex-basis:100%;flex-wrap:wrap;justify-content:flex-start;gap:8px 16px}} // Menu
      div {{position:relative;display:flex;align-items:center;gap:4px}} // Menu entry
        a bind(href=url text=title) if(url) {{%link%}} :hover{{opacity:.7}}
        span bind(text=title) if(is_heading)
        details if(items) {{position:relative}} // Submenu
          summary [aria-label="Show more"] "▾" {{list-style:none;cursor:pointer;padding:0 4px}}
          div repeat(items) {{position:absolute;top:calc(100% + 8px);left:-12px;z-index:20;min-width:220px;padding:14px;display:flex;flex-direction:column;gap:12px;background-color:{spec['bg']};color:{spec['ink']};border:1px solid {spec['line']};border-radius:{spec['radius']}}}
            div {{display:flex;flex-direction:column;gap:6px}}
              a bind(href=url text=title) if(url) {{font-weight:600;%link%}} :hover{{opacity:.7}}
              span bind(text=title) if(is_heading) {{font-weight:600}}
              div repeat(items) {{display:flex;flex-direction:column;gap:6px;padding-left:10px}}
                div
                  a bind(href=url text=title) if(url) {{%link%;%muted%}} :hover{{opacity:1}}
                  span bind(text=title) if(is_heading) {{%muted%}}
    form [method=get role=search] bind(action=commera.shop.search_url) {{display:flex;flex-shrink:0}} m{{flex:1}} // Search
      input [type=search name=search placeholder=Search aria-label="Search products"] {{width:156px;padding:7px 14px;border:1px solid {spec['line']};border-radius:{spec['pill_radius']};background-color:transparent;color:inherit;font:inherit;font-size:13.5px}} m{{width:100%}}
    a bind(href=commera.shop.cart_url) {{display:flex;align-items:center;gap:6px;font-weight:600;font-size:14px;white-space:nowrap;flex-shrink:0;%link%}} // Cart link
      span "Cart"
      span [data-commera-cart-count] "0" {{min-width:22px;padding:2px 7px;border-radius:999px;background-color:{spec['surface']};font-size:12.5px;text-align:center}}
"""


def _build_home_markup(spec: dict) -> str:
	hero = f"""
section {{width:100%;border-bottom:1px solid {spec['line']}}} // Hero section
  div {{max-width:1240px;margin:0 auto;padding:56px 28px 68px;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:48px;align-items:center}} m{{grid-template-columns:1fr;padding:32px 16px 40px;gap:28px}}
    div {{display:flex;flex-direction:column;gap:22px;align-items:flex-start}}
      h1 "{spec['hero_title']}" {{margin:0;font-size:clamp(36px,4.8vw,64px);line-height:1.05;font-weight:500}}
      p "{spec['hero_copy']}" {{margin:0;font-size:17px;line-height:1.6;max-width:48ch;color:{spec['muted']}}}
      div {{display:flex;flex-wrap:wrap;gap:12px;padding-top:6px}}
        a bind(href=commera.shop.products_url) "Shop All Products" %button%
        a bind(href=commera.shop.sale_url) "Shop the Sale" %button2%
    div {{aspect-ratio:16/11;overflow:hidden;border-radius:{spec['radius']};background-color:{spec['surface']}}}
      img [src="{spec['hero_image']}" alt="Kora and Loom studio collection"] {{width:100%;height:100%;object-fit:cover}}
"""
	story = f"""
section {{max-width:1240px;margin:0 auto;padding:24px 28px 64px}} m{{padding:16px 16px 40px}} // Editorial story
  div {{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:44px;align-items:center;padding:32px;border-radius:{spec['radius']};background-color:{spec['surface']};border:1px solid {spec['line']}}} m{{grid-template-columns:1fr;padding:20px;gap:24px}}
    div {{aspect-ratio:4/3;overflow:hidden;border-radius:{spec['radius']}}}
      img [src="{spec['story_image']}" alt="Kora and Loom studio craft"] {{width:100%;height:100%;object-fit:cover}}
    div {{display:flex;flex-direction:column;gap:16px;align-items:flex-start}}
      h2 "{spec['story_title']}" {{margin:0;font-size:clamp(26px,3vw,38px);line-height:1.15;font-weight:500}}
      p "{spec['story_copy']}" {{margin:0;font-size:15.5px;line-height:1.65;color:{spec['muted']}}}
      a [href="/demo"] "Explore Demo Guide →" %button2%
"""
	featured = markup.home_products(
		"featured_products", "Studio Favourites", "commera.shop.products_url", "Shop all", False
	)
	on_sale = markup.home_products("sale_products", "On Sale", "commera.shop.sale_url", "View all sale", True)
	header = _build_header_markup(spec)
	sections = [header, hero, markup.COLLECTIONS, featured, story, on_sale, markup.FOOTER]
	return "\n".join(_fill_theme_tokens(sec, spec) for sec in sections)


def _build_listing_markup(spec: dict) -> str:
	sections = [_build_header_markup(spec), markup.LISTING, markup.FOOTER]
	return "\n".join(_fill_theme_tokens(sec, spec) for sec in sections)


def _build_product_markup(spec: dict) -> str:
	sections = [_build_header_markup(spec), markup.PRODUCT, markup.RELATED, markup.FOOTER]
	return "\n".join(_fill_theme_tokens(sec, spec) for sec in sections)


def _markup_to_root_block(page_markup: str, spec: dict) -> dict:
	from builder.ai import markup as builder_markup
	from builder.ai.page_writer import convert_node

	nodes = builder_markup.load(page_markup)
	children = [block for node in nodes if (block := convert_node(node)) is not None]
	return {
		"element": "div",
		"originalElement": "body",
		"attributes": {},
		"baseStyles": {
			"display": "flex",
			"flexDirection": "column",
			"minHeight": "100vh",
			"backgroundColor": spec["bg"],
			"color": spec["ink"],
		},
		"blockId": "root",
		"children": children,
	}


def _save_and_publish_page(page_name: str, page_type: str, page_markup: str, spec: dict):
	root = _markup_to_root_block(page_markup, spec)
	problems = check_page(page_type, root)
	errors = [p.message for p in problems if not p.is_warning]
	if errors:
		frappe.throw(f"Builder theme '{spec['name']}' {page_type} check failed: {'; '.join(errors)}")

	page = frappe.get_doc("Builder Page", page_name)
	blocks_json = frappe.as_json([root])
	page.draft_blocks = blocks_json
	page.blocks = blocks_json
	page.head_html = _theme_head_html(spec)
	page.published = 1
	page.staging = 0
	page.disable_indexing = 1
	page.save(ignore_permissions=True)


def _build_single_theme(spec: dict):
	theme_name = spec["name"]
	if not frappe.db.exists("Shop Theme", theme_name):
		create_builder_theme(theme_name)

	pages = get_theme_pages(theme_name)
	markup_by_type = {
		HOME: _build_home_markup(spec),
		PRODUCT_LISTING: _build_listing_markup(spec),
		PRODUCT_DETAIL: _build_product_markup(spec),
	}
	for page_type, page_name in pages.items():
		if page_type in markup_by_type:
			_save_and_publish_page(page_name, page_type, markup_by_type[page_type], spec)

	preview_url = f"{IMG_ROOT}/theme-preview-{spec['slug']}.webp"
	frappe.db.set_value(
		"Shop Theme",
		theme_name,
		{"thumbnail": preview_url, "thumbnail_dark": preview_url},
		update_modified=False,
	)

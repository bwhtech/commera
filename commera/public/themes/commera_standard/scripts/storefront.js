function product_url(product) {
	return commera.url(`/products/${encodeURIComponent(product.handle)}`);
}

async function save_change(state, change, action = true) {
	state.busy = action;
	state.error = '';
	try {
		await change();
	} catch (error) {
		state.error = error.message;
	} finally {
		state.busy = false;
	}
}

// A change that ends in a navigation keeps busy set, so its button stays off while the next page loads.
// A page restored from the back/forward cache comes back with it still set, so the restore clears it.
const leaving_states = new Set();

globalThis.addEventListener('pageshow', (event) => {
	if (!event.persisted) return;
	for (const state of leaving_states) state.busy = false;
	leaving_states.clear();
});

async function save_change_and_leave(state, change, action = true) {
	state.busy = action;
	state.error = '';
	leaving_states.add(state);
	try {
		await change();
	} catch (error) {
		state.error = error.message;
		state.busy = false;
		leaving_states.delete(state);
	}
}

// Runs requests one after another, so the last reply to arrive is the server's latest state.
function request_queue() {
	let last = Promise.resolve();
	return (request) => {
		const reply = last.then(request, request);
		last = reply.catch(() => {});
		return reply;
	};
}

function typeahead() {
	return {
		query: '',
		results: null,
		// 'idle', 'loading', 'ready' (results answer the query, maybe with nothing) or 'failed'.
		status: 'idle',

		async search() {
			const query = this.query.trim();
			if (!query) {
				this.results = null;
				this.status = 'idle';
				return;
			}
			this.status = 'loading';
			let results;
			try {
				results = await commera.search.get_typeahead(query);
			} catch {
				if (query === this.query.trim()) {
					this.results = null;
					this.status = 'failed';
				}
				return;
			}
			if (query === this.query.trim()) {
				this.results = results;
				this.status = 'ready';
			}
		},

		// A method, not a getter: search_modal spreads typeahead(), which would freeze a getter's value.
		has_no_results() {
			return (
				this.status === 'ready' &&
				!this.results?.products.length &&
				!this.results?.categories.length
			);
		},

		product_url,

		money(product) {
			// A product the market does not sell has no price.
			return product.price === null
				? ''
				: commera.format.money(product.price, product.currency);
		},
	};
}

function form_state() {
	return {
		busy: false,
		error: '',
		saved: false,

		async submit(change, action) {
			this.saved = false;
			await save_change(this, change, action);
		},
	};
}

function product_form(product) {
	return {
		...product,
		size: product.size,
		qty: 1,
		image: 0,
		// Add to cart and the wishlist button are separate requests, so each has its own busy.
		is_wholesale: Boolean(product.is_wholesale),
		busy: false,
		wishlist_busy: false,
		error: '',
		missing_size: false,
		saved: product.in_wishlist,
		add_button_passed: false,
		added: false,
		stock_limit_variant: null,

		init() {
			if (this.min_qty > 1) {
				this.qty = this.min_qty;
			}
			this.$watch('size', () => {
				if (this.qty < this.min_qty) {
					this.qty = this.min_qty;
				}
			});
			// The root starts under the sticky header and reaches far below the viewport,
			// so the button stops intersecting only once it is hidden above.
			const header_height = document.querySelector('header')?.offsetHeight ?? 0;
			if (this.$refs.add_button) {
				new IntersectionObserver(
					([entry]) => {
						this.add_button_passed = !entry.isIntersecting;
						document.body.classList.toggle('has-buy-bar', this.add_button_passed);
					},
					{ rootMargin: `-${header_height}px 0px 100000px 0px` },
				).observe(this.$refs.add_button);
			}
			matchMedia('(width < 48rem)').addEventListener('change', (event) => {
				if (event.matches) this.$nextTick(() => this.scroll_rail_to_image());
			});
			const url = new URL(location.href);
			if (url.searchParams.has('save_to_wishlist')) {
				url.searchParams.delete('save_to_wishlist');
				history.replaceState(null, '', url);
				if (!product.is_guest && !this.saved) {
					this.toggle_wishlist();
				}
			}
		},

		get size_option() {
			return product.options.find(
				(option) => !option.values.some((value) => value.handle),
			);
		},

		get variant() {
			const selected = this.size_option
				? { [this.size_option.name]: this.size }
				: {};
			return commera.product.select_variant(product, selected);
		},

		get quantity_left() {
			const available = this.variant?.quantity_available;
			if (available == null) return null;
			const in_cart = Alpine.store('cart').quantity_of(this.variant.id);
			return Math.max(Math.floor(available) - in_cart, 0);
		},

		get at_stock_limit() {
			return this.stock_limit_variant === this.variant?.id;
		},

		add_one() {
			if (this.quantity_left !== null && this.qty >= this.quantity_left) {
				this.stock_limit_variant = this.variant.id;
				return;
			}
			this.qty++;
		},

		get min_qty() {
			return Math.max(Math.floor(this.variant?.min_order_qty || 1), 1);
		},

		get price() {
			// A variant the market does not sell has a null price, never another variant's.
			return this.variant ? this.variant.price : product.price;
		},

		get display_tiers() {
			const raw = this.variant?.volume_pricing ?? [];
			if (!raw.length || this.price == null) return [];
			const base = Number(this.price);
			const sorted = [...raw].sort(
				(a, b) => Number(a.min_qty) - Number(b.min_qty),
			);
			const tiers = [];
			const first_min = Math.floor(Number(sorted[0].min_qty));
			if (first_min > this.min_qty) {
				const max_base = first_min - 1;
				tiers.push({
					min_qty: this.min_qty,
					max_qty: max_base,
					label:
						this.min_qty === max_base
							? `${this.min_qty}`
							: `${this.min_qty}–${max_base}`,
					unit_price: base,
					save_pct: 0,
				});
			}
			for (const tier of sorted) {
				const min_qty = Math.floor(Number(tier.min_qty));
				const max_qty = tier.max_qty ? Math.floor(Number(tier.max_qty)) : null;
				let unit_price = base;
				if (tier.kind === 'rate' && tier.rate != null) {
					unit_price = Number(tier.rate);
				} else if (tier.kind === 'discount_percentage') {
					unit_price = base * (1 - Number(tier.discount_percentage) / 100);
				} else if (tier.kind === 'discount_amount') {
					unit_price = Math.max(base - Number(tier.discount_amount), 0);
				}
				const save_pct =
					base > 0 && unit_price < base
						? Math.round(((base - unit_price) / base) * 100)
						: 0;
				tiers.push({
					min_qty,
					max_qty,
					label: max_qty ? `${min_qty}–${max_qty}` : `${min_qty}+`,
					unit_price,
					save_pct,
				});
			}
			return tiers;
		},

		get active_tier() {
			const tiers = this.display_tiers;
			if (!tiers.length) return null;
			return (
				[...tiers].reverse().find((tier) => this.qty >= tier.min_qty) ??
				tiers[0]
			);
		},

		get effective_price() {
			return this.active_tier ? this.active_tier.unit_price : this.price;
		},

		get compare_at_price() {
			const compare_at_price = this.variant?.compare_at_price;
			return compare_at_price > this.effective_price ? compare_at_price : null;
		},

		get discount() {
			return Math.round(
				(1 - this.effective_price / this.compare_at_price) * 100,
			);
		},

		money(amount) {
			return amount === null
				? ''
				: commera.format.money(amount, product.currency);
		},

		move_image(step, count) {
			this.image = (this.image + step + count) % count;
		},

		scroll_rail_to_image() {
			const gallery = this.$refs.gallery;
			const direction = getComputedStyle(gallery).direction === 'rtl' ? -1 : 1;
			gallery.scrollTo({
				left: direction * this.image * gallery.clientWidth,
				behavior: 'instant',
			});
		},

		sync_image_with_scroll() {
			const gallery = this.$refs.gallery;
			if (gallery.scrollWidth <= gallery.clientWidth) return;
			this.image = Math.round(
				Math.abs(gallery.scrollLeft) / gallery.clientWidth,
			);
		},

		save(change, action) {
			return save_change(this, change, action);
		},

		async add_to_cart() {
			// The button stays enabled while busy so it keeps focus, and the drawer can return focus to it.
			if (this.busy) return;
			this.missing_size = !this.variant;
			if (this.missing_size) {
				return;
			}
			if (this.quantity_left !== null && this.qty > this.quantity_left) {
				this.stock_limit_variant = this.variant.id;
				this.qty = Math.max(this.quantity_left, 1);
				if (!this.quantity_left) return;
			}
			await this.save(async () => {
				await commera.cart.add_lines([
					{ item_code: this.variant.id, qty: this.qty },
				]);
				this.added = true;
				setTimeout(() => {
					this.added = false;
				}, 1500);
				globalThis.dispatchEvent(
					new CustomEvent('open-cart', { detail: { added: true } }),
				);
			}, 'add_to_cart');
		},

		async toggle_wishlist() {
			if (product.is_guest) {
				const url = new URL(location.href);
				url.searchParams.set('save_to_wishlist', '1');
				this.$dispatch('open-auth', { redirect: url.pathname + url.search });
				return;
			}
			if (this.wishlist_busy) {
				return;
			}
			this.wishlist_busy = true;
			this.error = '';
			try {
				await (this.saved
					? commera.wishlist.remove(product.id)
					: commera.wishlist.add(product.id));
				this.saved = !this.saved;
			} catch (error) {
				this.error = error.message;
			} finally {
				this.wishlist_busy = false;
			}
		},
	};
}

function accordion(section_id) {
	return {
		open: 'description',

		select(event) {
			if (event.detail.section !== section_id) {
				return;
			}
			const block = [
				...this.$root.querySelectorAll('[data-commera-block]'),
			].find((element) => element.dataset.commeraBlock === event.detail.id);
			if (block) {
				this.open = block.dataset.accordionKey;
			}
		},
	};
}

function listing_filters() {
	return {
		open: '',

		toggle(name) {
			this.open = this.open === name ? '' : name;
		},

		close() {
			if (!this.open) return;
			this.$el.querySelector(`[data-filter="${this.open}"]`).focus();
			this.open = '';
		},

		apply() {
			const values = {};
			for (const [key, value] of new FormData(this.$el)) {
				if (value !== '') {
					values[key] = values[key] ? `${values[key]},${value}` : value;
				}
			}
			const query = new URLSearchParams(values).toString();
			globalThis.location.assign(
				query ? `${this.$el.action}?${query}` : this.$el.action,
			);
		},
	};
}

function order_summary() {
	return {
		code: '',
		busy: false,
		error: '',

		async init() {
			const url = new URL(globalThis.location.href);
			const code = url.searchParams.get('discount');
			if (!code) {
				return;
			}
			url.searchParams.delete('discount');
			history.replaceState(history.state, '', url);
			this.code = code;
			await this.apply_code();
		},

		get cart() {
			return this.$store.cart.cart;
		},

		get discount_codes() {
			return this.all_codes.filter((code_state) => !code_state.removed);
		},

		get removed_codes() {
			return this.all_codes.filter((code_state) => code_state.removed);
		},

		get all_codes() {
			return this.summary?.discount_codes ?? this.cart?.discount_codes ?? [];
		},

		get discounts() {
			return this.summary?.discounts ?? this.cart?.discounts ?? [];
		},

		get cart_taxes() {
			return this.summary ? [] : this.cart?.taxes ?? [];
		},

		get subtotal() {
			return (
				this.summary?.items_total ??
				this.cart?.items_total ??
				(this.cart?.discounts ?? []).reduce(
					(subtotal, discount) => subtotal + discount.amount,
					this.cart?.total ?? 0,
				)
			);
		},

		signed_money(amount) {
			return this.$store.cart.signed_money(amount);
		},

		money(amount) {
			return this.$store.cart.money(amount);
		},

		async apply_code() {
			const code = this.code.trim();
			await save_change(
				this,
				async () => {
					await commera.cart.apply_discount(code);
					this.code = '';
				},
				'apply',
			);
		},

		async remove_code(code) {
			await save_change(
				this,
				() => commera.cart.remove_discount(code),
				`remove:${code}`,
			);
		},
	};
}

function blank_address(country) {
	return {
		first_name: '',
		last_name: '',
		address_line1: '',
		address_line2: '',
		city: '',
		state: '',
		pincode: '',
		country: country ?? '',
		phone: '',
	};
}

function address_form(address, country) {
	const form = blank_address(country);
	for (const key of Object.keys(form)) {
		form[key] = address[key] ?? form[key];
	}
	return form;
}

function blank_phone(country_code) {
	return {
		country: country_code ?? '',
		picked: false,
		open: false,
		query: '',
		active: 0,
	};
}

function flag(country_code) {
	return String.fromCodePoint(
		...(country_code ?? '')
			.toUpperCase()
			.split('')
			.map((character) => 127397 + character.charCodeAt()),
	);
}

// A form the shopper filled before switching markets, for the same page in the new market.
const MARKET_SWITCH_DRAFT = 'commera:market-switch-draft';

globalThis.addEventListener('commera:auth-changed', () => {
	try {
		globalThis.sessionStorage?.removeItem(MARKET_SWITCH_DRAFT);
	} catch {
		// Storage may be disabled by the browser.
	}
});

function save_market_draft(page, draft, destination, scope) {
	try {
		globalThis.sessionStorage.setItem(
			MARKET_SWITCH_DRAFT,
			JSON.stringify({
				page,
				draft,
				destination,
				scope,
				expires: Date.now() + 300000,
			}),
		);
	} catch {
		// Without storage the new market's page starts with a blank form.
	}
}

function take_market_draft(page, scope) {
	try {
		const saved = JSON.parse(
			globalThis.sessionStorage.getItem(MARKET_SWITCH_DRAFT),
		);
		globalThis.sessionStorage.removeItem(MARKET_SWITCH_DRAFT);
		return saved?.page === page &&
			saved.scope === scope &&
			saved.expires > Date.now() &&
			saved.destination ===
				`${globalThis.location.pathname}${globalThis.location.search ?? ''}`
			? saved.draft
			: null;
	} catch {
		return null;
	}
}

// Picking a country that another market sells to offers a switch to that market.
// `switches`: the market of each country name, and each market's URL and prompt.
function market_switch(switches) {
	return {
		switches: switches ?? { countries: {}, markets: {} },
		market_offer: null,

		// True when `country` is in another market: the shopper is asked first.
		offer_market(country, title, on_decline) {
			this.market_offer = null;
			const market = this.switches.markets[this.switches.countries[country]];
			if (!market) {
				return false;
			}
			this.market_offer = {
				prompt: market.prompt.replace('{0}', title || country),
				url: market.url,
				on_decline,
			};
			return true;
		},

		decline_market() {
			this.market_offer?.on_decline?.();
			this.market_offer = null;
		},

		switch_market(page, draft) {
			this.busy = 'market';
			leaving_states.add(this);
			save_market_draft(
				page,
				draft,
				this.market_offer.url,
				this.switches.draft_scope,
			);
			globalThis.location.assign(this.market_offer.url);
		},
	};
}

function country_code(config, country) {
	return config.phone_countries.find((option) => option.name === country)?.code;
}

function selected_title(event) {
	return event?.target?.selectedOptions?.[0]?.text?.trim();
}

function checkout(config) {
	return {
		...market_switch(config.market_switches),
		config,
		state: null,
		ready: false,
		sign_in_required: false,
		editing_address: true,
		email: config.email ?? '',
		delivery_method: 'ship',
		pickup_location: '',
		billing_same: true,
		choices: {
			shipping: config.saved_addresses[0] ?? 'new',
			billing: config.saved_addresses[0] ?? 'new',
		},
		forms: {
			shipping: blank_address(config.country),
			billing: blank_address(config.country),
		},
		phones: {
			shipping: blank_phone(country_code(config, config.country)),
			billing: blank_phone(country_code(config, config.country)),
		},
		address_formats: {},
		shipping_options: [],
		shipping_reason: null,
		payment_methods: [],
		payment_method: '',
		po_no: '',
		summary_open: false,
		// The section the error belongs to; null once an action succeeds.
		step: null,
		busy: false,
		error: '',
		// The option the shopper just picked, while it saves; the radio shows it, then the server's.
		chosen_shipping_option: null,
		// Address, option, refresh and payment requests all rewrite state, so they run one at a time.
		queue: request_queue(),

		async init() {
			this.$watch('billing_same', () => this.offer_address_market());
			for (const kind of ['shipping', 'billing']) {
				this.$watch(`forms.${kind}.country`, (country) =>
					this.load_address_format(country),
				);
			}
			this.load_address_format(this.forms.shipping.country);
			this.$watch('delivery_method', () => this.offer_address_market());
			globalThis.addEventListener('commera:cart-updated', () => this.refresh());
			globalThis.addEventListener('commera:checkout-updated', (event) =>
				this.show_state(event.detail),
			);
			try {
				this.state = await commera.checkout.get();
			} catch (error) {
				this.sign_in_required = error.status === 403;
				this.error = error.message;
			}
			if (this.state) {
				this.restore_state();
			}
			this.restore_market_draft();
			if (!this.editing_address) {
				await this.load_options();
			}
			this.ready = true;
		},

		// The form as the shopper left it in the market they switched from.
		restore_market_draft() {
			const draft = take_market_draft('checkout', this.switches.draft_scope);
			if (!draft) {
				return;
			}
			Object.assign(this, {
				forms: { ...this.forms, ...draft.forms },
				choices: { ...this.choices, ...draft.choices },
				billing_same: draft.billing_same ?? this.billing_same,
				delivery_method: 'ship',
				editing_address: true,
			});
			if (this.config.is_guest && draft.email) {
				this.email = draft.email;
			}
		},

		choose_country(kind, event) {
			this.forms[kind].state = '';
			this.follow_phone_country(kind);
			this.offer_market(event.target.value, selected_title(event), () => {
				this.forms[kind].country = this.config.country ?? '';
				this.follow_phone_country(kind);
			});
		},

		address_format(kind) {
			return (
				this.address_formats[this.forms[kind].country] ??
				this.config.default_address_format
			);
		},

		async load_address_format(country) {
			if (!country || this.address_formats[country]) {
				return;
			}
			try {
				this.address_formats[country] =
					await commera.shop.get_address_format(country);
			} catch {
				this.address_formats[country] = this.config.default_address_format;
			}
		},

		follow_phone_country(kind) {
			const phone = this.phones[kind];
			if (!phone.picked) {
				phone.country =
					country_code(this.config, this.forms[kind].country) ?? phone.country;
			}
		},

		flag,

		phone_country(kind) {
			return this.config.phone_countries.find(
				(option) => option.code === this.phones[kind].country,
			);
		},

		phone_isd(kind) {
			return this.phone_country(kind)?.isd ?? '';
		},

		phone_options(kind) {
			const query = this.phones[kind].query.trim().toLowerCase();
			if (!query) {
				return this.config.phone_countries;
			}
			return this.config.phone_countries.filter(
				(option) =>
					option.title.toLowerCase().includes(query) ||
					option.name.toLowerCase().includes(query) ||
					option.isd.includes(query) ||
					option.code === query,
			);
		},

		toggle_phone_list(kind) {
			if (this.phones[kind].open) {
				this.close_phone_list(kind);
			} else {
				this.open_phone_list(kind);
			}
		},

		async open_phone_list(kind) {
			const phone = this.phones[kind];
			phone.open = true;
			phone.query = '';
			phone.active = Math.max(
				0,
				this.config.phone_countries.findIndex(
					(option) => option.code === phone.country,
				),
			);
			await this.$nextTick();
			this.$refs[`${kind}_phone_search`]?.focus();
			this.$refs[`${kind}_phone_list`]?.children[phone.active]?.scrollIntoView({
				block: 'nearest',
			});
		},

		close_phone_list(kind) {
			this.phones[kind].open = false;
		},

		async pick_phone_country(kind, option) {
			Object.assign(this.phones[kind], {
				country: option.code,
				picked: true,
				open: false,
			});
			await this.$nextTick();
			this.$refs[`${kind}_phone_input`]?.focus();
		},

		pick_active_phone_country(kind) {
			const option = this.phone_options(kind)[this.phones[kind].active];
			if (option) {
				this.pick_phone_country(kind, option);
			}
		},

		move_phone_active(kind, step) {
			const count = this.phone_options(kind).length;
			if (!count) {
				return;
			}
			const phone = this.phones[kind];
			phone.active = (phone.active + step + count) % count;
			this.$refs[`${kind}_phone_list`]?.children[phone.active]?.scrollIntoView({
				block: 'nearest',
			});
		},

		stored_phone(kind) {
			const typed = this.forms[kind].phone.trim();
			if (typed.startsWith('+')) {
				return typed;
			}
			const digits = typed.replace(/\D/g, '').replace(/^0+/, '');
			return digits ? `${this.phone_isd(kind)} ${digits}` : '';
		},

		restore_phone(kind, address) {
			const preferred = country_code(this.config, address.country);
			const match = /^(\+\d{1,4})\s+(.*)$/.exec(address.phone ?? '');
			const options = match
				? this.config.phone_countries.filter(
						(option) => option.isd === match[1],
				  )
				: [];
			const option =
				options.find((candidate) => candidate.code === preferred) ?? options[0];
			this.phones[kind] = {
				...blank_phone(option?.code ?? preferred),
				picked: Boolean(option) && option.code !== preferred,
			};
			if (option) {
				this.forms[kind].phone = match[2];
			}
		},

		// A saved address may be in another market too.
		offer_address_market() {
			this.market_offer = null;
			if (this.delivery_method !== 'ship') {
				return false;
			}
			const kinds = this.billing_same ? ['shipping'] : ['shipping', 'billing'];
			return kinds.some((kind) => {
				const choice = this.choices[kind];
				const country =
					choice === 'new'
						? this.forms[kind].country
						: this.config.saved_countries?.[choice];
				return this.offer_market(country, null, () => {
					this.choices[kind] = 'new';
					this.forms[kind].country = this.config.country ?? '';
					this.follow_phone_country(kind);
				});
			});
		},

		accept_market_switch() {
			if (!this.offer_address_market()) {
				return;
			}
			this.switch_market('checkout', {
				forms: this.forms,
				choices: this.choices,
				billing_same: this.billing_same,
				email: this.email,
			});
		},

		async show_state(state) {
			this.state = state;
			this.restore_state();
			if (!this.editing_address) {
				await this.load_options();
			}
		},

		restore_state() {
			const { state } = this;
			if (state.email && this.config.is_guest) {
				this.email = state.email;
			}
			if (state.po_no !== undefined) {
				this.po_no = state.po_no || '';
			}
			// Set both ways: an agent can move a checkout from pickup back to delivery.
			this.delivery_method = state.is_store_pickup ? 'pickup' : 'ship';
			if (state.is_store_pickup) {
				this.pickup_location = state.store;
			} else if (state.shipping_address) {
				this.restore_address('shipping', state.shipping_address);
				this.billing_same =
					state.billing_address?.name === state.shipping_address.name;
				if (!this.billing_same && state.billing_address) {
					this.restore_address('billing', state.billing_address);
				}
			}
			this.editing_address = !(state.is_store_pickup || state.shipping_address);
		},

		restore_address(kind, address) {
			if (this.config.saved_addresses.includes(address.name)) {
				this.choices[kind] = address.name;
				return;
			}
			this.choices[kind] = 'new';
			this.forms[kind] = address_form(address, this.config.country);
			this.restore_phone(kind, address);
		},

		// A background reload after the cart changed: it leaves busy to the shopper's own action.
		async refresh() {
			if (!this.state) {
				return;
			}
			try {
				await this.queue(async () => {
					this.state = await commera.checkout.get();
					if (!this.editing_address) {
						await this.load_options();
					}
				});
			} catch (error) {
				this.step = 'payment';
				this.error = error.message;
			}
		},

		// Until the checkout and the cart are both read; a failed or empty cart shows its own state.
		get is_loading() {
			const cart = this.$store.cart;
			if (this.sign_in_required || cart.status === 'failed') {
				return false;
			}
			return cart.status === 'loading' || (!this.ready && cart.count > 0);
		},

		get shown_shipping_option() {
			return this.chosen_shipping_option ?? this.state?.shipping_option;
		},

		async load_options() {
			const [shipping, payment_methods] = await Promise.all([
				this.state?.is_store_pickup
					? { options: [], reason: 'store_pickup' }
					: commera.checkout.list_shipping_options(),
				commera.checkout.list_payment_methods(),
			]);
			this.shipping_options = shipping.options;
			this.shipping_reason = shipping.reason;
			this.payment_methods = payment_methods;
			if (
				!payment_methods.some((method) => method.id === this.payment_method)
			) {
				this.payment_method = '';
			}
		},

		address_input(kind) {
			return this.choices[kind] === 'new'
				? { ...this.forms[kind], phone: this.stored_phone(kind) }
				: this.choices[kind];
		},

		async save_address() {
			this.step = 'address';
			this.market_offer = null;
			if (this.offer_address_market()) {
				return;
			}
			const email = this.config.is_guest ? this.email.trim() : undefined;
			await save_change(
				this,
				() =>
					this.queue(async () => {
						this.state =
							this.delivery_method === 'pickup'
								? await commera.checkout.set_store_pickup({
										warehouse: this.pickup_location,
										email,
								  })
								: await commera.checkout.set_addresses({
										billing_address: this.address_input(
											this.billing_same ? 'shipping' : 'billing',
										),
										shipping_address: this.billing_same
											? undefined
											: this.address_input('shipping'),
										email,
								  });
						await this.load_options();
						this.editing_address = false;
					}),
				'address',
			);
			if (!this.error) this.step = null;
		},

		async choose_shipping_option(option_id) {
			if (this.busy) {
				return;
			}
			this.step = 'shipping';
			this.chosen_shipping_option = option_id;
			await save_change(
				this,
				() =>
					this.queue(async () => {
						this.state = await commera.checkout.set_shipping_option(option_id);
						this.payment_methods =
							await commera.checkout.list_payment_methods();
					}),
				`shipping:${option_id}`,
			);
			// Saved or refused, the radio now shows the option the server holds.
			this.chosen_shipping_option = null;
			if (!this.error) this.step = null;
		},

		async pay() {
			if (this.busy) {
				return;
			}
			this.step = 'payment';
			let price_changed = false;
			await save_change_and_leave(
				this,
				() =>
					this.queue(async () => {
						try {
							if (this.config.b2b?.enabled && this.config.b2b?.is_approved_buyer) {
								await b2b_post('set_checkout_po_number', {
									po_no: this.po_no.trim(),
								});
							}
							const session = await commera.checkout.start_payment({
								payment_method: this.payment_method,
								expected_total: this.total,
							});
							globalThis.location.assign(session.redirect_url);
						} catch (error) {
							price_changed = error.exc_type === 'CheckoutPriceChangedError';
							throw error;
						}
					}),
				'pay',
			);
			if (price_changed) {
				await this.refresh();
			}
		},

		get is_cash_on_delivery() {
			return this.payment_methods.some(
				(method) =>
					method.id === this.payment_method && method.is_cash_on_delivery,
			);
		},

		get is_invoice_payment() {
			return this.payment_methods.some(
				(method) => method.id === this.payment_method && method.is_invoice,
			);
		},

		get invoice_over_credit() {
			const credit = this.config.b2b?.credit;
			if (!credit?.credit_limit || credit.bypass) return false;
			return this.total > Number(credit.available ?? 0);
		},

		get invoice_detail_parts() {
			const b2b = this.config.b2b;
			if (!b2b?.can_use_invoice) return [];
			const escape = (str) =>
				String(str ?? '')
					.replace(/&/g, '&amp;')
					.replace(/</g, '&lt;')
					.replace(/>/g, '&gt;');
			const parts = [];
			if (b2b.company_name) parts.push(escape(b2b.company_name));
			if (b2b.estimated_due_date) {
				const formatted = new Intl.DateTimeFormat(
					document.documentElement.lang || 'en',
					{ month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' },
				).format(new Date(`${b2b.estimated_due_date}T00:00:00Z`));
				const template = b2b.due_label || 'Due {0}';
				parts.push(escape(template.replace('{0}', formatted)));
			}
			if (b2b.credit?.credit_limit > 0 && b2b.credit.available != null) {
				const label = escape(b2b.available_credit_label || 'Available credit');
				parts.push(
					`${label}: <span class="tabular font-medium text-ink-gray-8">${this.money(b2b.credit.available)}</span>`,
				);
			}
			return parts;
		},

		get summary() {
			const summary = this.state?.summary;
			return this.is_cash_on_delivery ? summary?.cash_on_delivery : summary;
		},

		get total() {
			const total = this.summary?.total ?? this.$store.cart.cart?.total ?? 0;
			return this.shipping_pending
				? total - (this.summary?.shipping ?? 0)
				: total;
		},

		get shipping_amount() {
			return (this.summary?.shipping_discounts ?? []).reduce(
				(shipping, discount) => shipping + discount.amount,
				this.summary?.shipping ?? 0,
			);
		},

		get needs_shipping_option() {
			return (
				!this.state?.is_store_pickup &&
				this.shipping_options.length > 0 &&
				!this.state?.shipping_option
			);
		},

		get delivery_unavailable() {
			return (
				!this.state?.is_store_pickup && this.shipping_reason === 'unavailable'
			);
		},

		get shipping_pending() {
			return this.editing_address || this.needs_shipping_option;
		},

		get address_recap() {
			if (this.state?.is_store_pickup) {
				return this.config.pickup_titles[this.state.store] ?? this.state.store;
			}
			const address = this.state?.shipping_address ?? {};
			return [
				address.address_line1,
				address.address_line2,
				address.city,
				address.state,
				address.pincode,
				this.config.country_titles?.[address.country] ?? address.country,
			]
				.filter(Boolean)
				.join(', ');
		},

		signed_money(amount) {
			return this.$store.cart.signed_money(amount);
		},

		money(amount) {
			return this.$store.cart.money(amount);
		},
	};
}

function cart_link({ lines, is_merge, next_url, leave }) {
	return {
		status: lines.length ? 'adding' : 'done',
		error: '',

		async init() {
			if (!lines.length) return;
			if (!history.state?.cart_link_applied) {
				try {
					if (is_merge) {
						await commera.cart.add_lines(lines);
					} else {
						const cart = await commera.cart.get();
						await commera.cart.set_lines(lines, cart?.revision ?? null);
					}
				} catch (error) {
					this.error = error.message;
					this.status = 'failed';
					return;
				}
				history.replaceState({ ...history.state, cart_link_applied: true }, '');
			}
			this.status = 'done';
			if (leave) globalThis.location.replace(next_url);
		},
	};
}

function order_confirmation() {
	return {
		// 'checking', then 'paid', 'pending' (asked again every few seconds, a few times) or 'failed'.
		status: 'checking',
		error: '',
		is_cash_on_delivery: ['COD', 'Invoice'].includes(
			new URLSearchParams(globalThis.location.search).get('payment_mode'),
		),
		order: null,
		details: null,
		polls: 0,
		max_polls: 10,

		async init() {
			const params = new URLSearchParams(globalThis.location.search);
			const reference_id =
				params.get('reference_id') ??
				params.get('payment_id') ??
				params.get('session_id');
			if (!reference_id) {
				this.status = 'failed';
				return;
			}
			await this.check(reference_id);
		},

		get is_still_polling() {
			return this.status === 'pending' && this.polls < this.max_polls;
		},

		async check(reference_id) {
			let result;
			try {
				result = await commera.checkout.complete(reference_id);
			} catch (error) {
				// A server error or lost connection says nothing about the payment, so it is asked again.
				if (error.status === 0 || error.status >= 500) {
					this.poll_again(reference_id);
					return;
				}
				this.error = error.message;
				this.status = 'failed';
				return;
			}
			if (result.status === 'Pending') {
				this.order = result.order;
				this.poll_again(reference_id);
				return;
			}
			const [cart, details] = await Promise.all([
				commera.cart.get().catch(() => null),
				result.order ? this.get_details(result.order) : null,
			]);
			if (cart) {
				Alpine.store('cart').cart = cart;
			}
			this.order = result.order;
			this.details = details;
			this.status =
				{ Paid: 'paid', Pending: 'pending' }[result.status] ?? 'failed';
		},

		poll_again(reference_id) {
			this.status = 'pending';
			this.polls += 1;
			if (this.polls < this.max_polls) {
				setTimeout(() => this.check(reference_id), 3000);
			}
		},

		get_details(order) {
			const key = new URL(
				order.link,
				globalThis.location.origin,
			).searchParams.get('key');
			return commera.account
				.get_order(order.name, key ?? undefined)
				.catch(() => null);
		},

		signed_money(amount) {
			return commera.format.signed_money(amount, this.order?.currency);
		},

		money(amount) {
			return commera.format.money(amount, this.order?.currency);
		},
	};
}

document.addEventListener('alpine:init', () => {
	Alpine.store('cart', {
		cart: null,
		// 'loading' until the cart is read, then 'ready', or 'failed' with a retry.
		status: 'loading',
		open: false,
		busy: false,
		error: '',
		stock_limit_line: null,

		get count() {
			return this.cart?.total_quantity ?? 0;
		},

		// A line the market has no price for: checkout refuses the cart until it is removed.
		get has_unavailable() {
			return (this.cart?.lines ?? []).some((line) => line.available === false);
		},

		async init() {
			globalThis.addEventListener('commera:cart-updated', (event) => {
				this.cart = event.detail;
				this.status = 'ready';
			});
			await this.load();
		},

		async load() {
			this.status = 'loading';
			try {
				this.cart = await commera.cart.get();
				this.status = 'ready';
			} catch (error) {
				this.error = error.message;
				this.status = 'failed';
			}
		},

		save(change, action) {
			return save_change(this, change, action);
		},

		quantity_of(item_code) {
			return (this.cart?.lines ?? [])
				.filter((line) => line.item_code === item_code)
				.reduce((sum, line) => sum + line.qty, 0);
		},

		async add_one(line) {
			const available = line.quantity_available;
			if (
				available != null &&
				this.quantity_of(line.item_code) >= Math.floor(available)
			) {
				this.stock_limit_line = line.line_id;
				return;
			}
			await this.set_quantity(line, line.qty + 1);
		},

		async set_quantity(line, qty) {
			this.stock_limit_line = null;
			await this.save(
				() => commera.cart.update_lines([{ line_id: line.line_id, qty }]),
				`quantity:${line.line_id}`,
			);
		},

		async remove(line) {
			await this.save(
				() => commera.cart.remove_lines([line.line_id]),
				`remove:${line.line_id}`,
			);
		},

		async checkout() {
			await save_change_and_leave(
				this,
				() => commera.cart.go_to_checkout(),
				'checkout',
			);
		},

		signed_money(amount) {
			return commera.format.signed_money(amount, this.cart?.currency);
		},

		money(amount) {
			return commera.format.money(amount, this.cart?.currency);
		},

		product_url,
	});

	Alpine.data('typeahead', typeahead);
	Alpine.data('product_form', product_form);
	Alpine.data('listing_filters', listing_filters);
	Alpine.data('accordion', accordion);
	Alpine.data('order_summary', order_summary);
	Alpine.data('checkout', checkout);
	Alpine.data('order_confirmation', order_confirmation);
	Alpine.data('cart_link', cart_link);

	Alpine.data('search_modal', () => ({
		...typeahead(),
		open: false,

		show() {
			this.open = true;
			this.$nextTick(() => this.$refs.search_input.focus());
		},
	}));

	Alpine.data('wishlist', (count) => ({
		...form_state(),
		count,
		removed: [],

		async remove(product) {
			await this.submit(async () => {
				const wishlist = await commera.wishlist.remove(product);
				this.removed.push(product);
				this.count = wishlist.count;
			}, `remove:${product}`);
		},
	}));

	Alpine.data('profile_form', (profile) => ({
		...form_state(),
		profile,

		async save() {
			await this.submit(async () => {
				this.profile = await commera.account.update_profile(this.profile);
				this.saved = true;
			});
		},
	}));

	// `default_country`: a secondary market's country for a new address.
	Alpine.data('address_book', (addresses, switches, default_country) => ({
		...form_state(),
		...market_switch(switches),
		addresses,
		default_country: default_country ?? '',
		form: null,

		init() {
			this.form = take_market_draft('address_book', this.switches.draft_scope);
		},

		edit(address = {}) {
			this.error = '';
			this.market_offer = null;
			this.form = { country: this.default_country, ...address };
		},

		close() {
			this.error = '';
			this.market_offer = null;
			this.form = null;
		},

		choose_country(event) {
			this.offer_market(event.target.value, selected_title(event), () => {
				this.form.country = this.default_country;
			});
		},

		accept_market_switch() {
			this.switch_market('address_book', this.form);
		},

		async save() {
			await this.submit(async () => {
				await commera.account.save_address(this.form);
				this.addresses = await commera.account.list_addresses();
				this.form = null;
			});
		},

		async remove(address) {
			await this.submit(async () => {
				await commera.account.delete_address(address.name);
				this.addresses = this.addresses.filter(
					(entry) => entry.name !== address.name,
				);
			}, `remove:${address.name}`);
		},
	}));

	Alpine.data('auth_form', ({ mode, redirect }) => ({
		...form_state(),
		mode,
		redirect,
		step: 'details',
		first_name: '',
		last_name: '',
		email: '',
		code: '',
		resent: false,
		// Seconds until another code may be asked for; it starts when a code is sent.
		resend_wait: 0,
		resend_timer: null,

		start_resend_wait() {
			clearInterval(this.resend_timer);
			this.resend_wait = 15;
			this.resend_timer = setInterval(() => {
				this.resend_wait -= 1;
				if (this.resend_wait <= 0) clearInterval(this.resend_timer);
			}, 1000);
		},

		switch_mode(next_mode) {
			this.mode = next_mode;
			this.step = 'details';
			this.code = '';
			this.error = '';
		},

		async request_code() {
			if (this.mode === 'login') {
				await commera.auth.send_login_code(this.email);
			} else {
				await commera.auth.send_signup_code({
					email: this.email,
					first_name: this.first_name,
					last_name: this.last_name,
				});
			}
		},

		async send_code() {
			await this.submit(async () => {
				await this.request_code();
				this.resent = false;
				this.code = '';
				this.step = 'code';
				this.start_resend_wait();
			}, 'send');
		},

		async resend_code() {
			if (this.resend_wait > 0) {
				return;
			}
			await this.submit(async () => {
				await this.request_code();
				this.resent = true;
				this.code = '';
				this.start_resend_wait();
			}, 'resend');
		},

		async verify() {
			this.resent = false;
			await save_change_and_leave(
				this,
				async () => {
					if (this.mode === 'login') {
						await commera.auth.log_in({ email: this.email, code: this.code });
					} else {
						await commera.auth.sign_up({
							email: this.email,
							first_name: this.first_name,
							last_name: this.last_name,
							code: this.code,
						});
					}
					if (this.redirect) {
						location.assign(this.redirect);
					} else {
						location.reload();
					}
				},
				'verify',
			);
		},
	}));

	Alpine.data('log_out_button', () => ({
		busy: false,
		error: '',

		async log_out() {
			await save_change_and_leave(this, async () => {
				await commera.auth.log_out();
				location.assign(commera.url('/'));
			});
		},
	}));

	Alpine.data(
		'order_detail',
		({
			name,
			currency = '',
			returnable_items = [],
			reasons = [],
			pending_items = [],
			returned_items = [],
		}) => ({
			...form_state(),
			returnable_items,
			reasons_list: reasons,
			pending_items,
			returned_items,
			confirm_cancel: false,
			show_return: false,
			selected: [],
			reasons: {},
			return_qtys: {},
			copied_key: null,
			live_announcement: '',
			_copy_timer: null,

			init() {
				for (const item of this.returnable_items) {
					this.return_qtys[item.item_code] = item.max_qty;
				}
			},

			announce(message) {
				this.live_announcement = '';
				this.$nextTick(() => {
					this.live_announcement = message;
				});
			},

			toggle_return() {
				this.show_return = !this.show_return;
				this.confirm_cancel = false;
			},

			close_return() {
				this.show_return = false;
				this.$nextTick(() => this.$refs.returnTrigger?.focus());
			},

			toggle_cancel() {
				this.confirm_cancel = !this.confirm_cancel;
				this.show_return = false;
			},

			close_cancel() {
				this.confirm_cancel = false;
				this.$nextTick(() => this.$refs.cancelTrigger?.focus());
			},

			step_return_qty(code, delta, max_qty) {
				const current = Number(this.return_qtys[code] || max_qty);
				const next = Math.min(Math.max(current + delta, 1), max_qty);
				this.return_qtys[code] = next;
			},

			format_money(amount) {
				return commera.format?.money
					? commera.format.money(amount, currency)
					: `${currency} ${Number(amount || 0).toFixed(2)}`;
			},

			get estimated_refund_html() {
				const amount = this.returnable_items.reduce((sum, item) => {
					if (!this.selected.includes(item.item_code)) return sum;
					const qty = Number(this.return_qtys[item.item_code] || item.max_qty);
					const unit = Number(item.refund_per_unit ?? item.rate ?? 0);
					return sum + qty * unit;
				}, 0);
				return this.format_money(amount);
			},

			async copy_text(key, value, label = 'Copied') {
				const text = String(value ?? '');
				let copied = false;
				if (navigator.clipboard?.writeText) {
					try {
						await navigator.clipboard.writeText(text);
						copied = true;
					} catch {
						copied = false;
					}
				}
				if (!copied && document.execCommand) {
					const input = document.createElement('textarea');
					input.value = text;
					input.setAttribute('readonly', '');
					input.style.position = 'fixed';
					input.style.opacity = '0';
					document.body.appendChild(input);
					input.select();
					try {
						copied = document.execCommand('copy');
					} catch {
						copied = false;
					}
					input.remove();
				}
				if (!copied) {
					this.announce('Could not copy automatically');
					return;
				}
				this.copied_key = key;
				this.announce(label);
				clearTimeout(this._copy_timer);
				this._copy_timer = setTimeout(() => {
					if (this.copied_key === key) this.copied_key = null;
				}, 2000);
			},

			async cancel() {
				await save_change_and_leave(this, async () => {
					await commera.orders.cancel(name);
					location.reload();
				});
			},

			async request_return() {
				await this.submit(async () => {
					const result = await commera.orders.request_return(
						name,
						this.selected.map((item_code) => ({
							item_code,
							qty: this.return_qtys[item_code],
							reason: this.reasons[item_code],
						})),
					);
					this.pending_items = result.pending_items ?? [];
					this.returned_items = result.returned_items ?? [];
					const locked = new Set([
						...this.pending_items,
						...this.returned_items,
					]);
					this.returnable_items = this.returnable_items.filter(
						(item) => !locked.has(item.item_code),
					);
					this.selected = [];
					this.show_return = false;
					this.announce('Return request submitted');
				});
			},
		}),
	);

	Alpine.data('track_order', () => ({
		...form_state(),
		order_number: '',
		email: '',
		message: '',

		async send() {
			await this.submit(async () => {
				this.message = await commera.orders.send_order_link({
					order_number: this.order_number,
					email: this.email,
				});
			});
		},
	}));

	Alpine.data('newsletter', () => ({
		email: '',
		busy: false,
		error: '',
		subscribed: false,

		async subscribe() {
			if (this.busy) return;
			await save_change(this, async () => {
				await commera.shop.subscribe_to_newsletter(this.email);
				this.subscribed = true;
			});
		},
	}));

	Alpine.data('cart_quote_form', ({ detail_url, min_order_amount = 0 }) => ({
		open: new URLSearchParams(globalThis.location.search).has('quote'),
		min_order_amount: Number(min_order_amount) || 0,
		today: new Date().toISOString().slice(0, 10),
		po_no: '',
		needed_by: '',
		buyer_note: '',
		busy: false,
		error: '',
		scrolled_once: false,

		get below_min_order() {
			return (
				this.min_order_amount > 0 &&
				Number(Alpine.store('cart').cart?.total ?? 0) < this.min_order_amount
			);
		},

		init() {
			const scroll_if_ready = () => {
				if (
					!this.open ||
					this.scrolled_once ||
					globalThis.innerWidth >= 1024 ||
					Alpine.store('cart').status !== 'ready' ||
					!Alpine.store('cart').count
				) {
					return;
				}
				this.scrolled_once = true;
				this.$nextTick(() => {
					setTimeout(() => {
						this.$refs.quote_section?.scrollIntoView({
							behavior: matchMedia('(prefers-reduced-motion: reduce)').matches
								? 'instant'
								: 'smooth',
							block: 'start',
						});
					}, 80);
				});
			};
			this.$watch(() => Alpine.store('cart').status, scroll_if_ready);
			this.$watch(() => Alpine.store('cart').count, scroll_if_ready);
			scroll_if_ready();
		},

		async submit() {
			if (this.busy) return;
			await save_change_and_leave(this, async () => {
				const quote = await b2b_post('submit_quote', {
					po_no: this.po_no.trim() || undefined,
					needed_by: this.needed_by || undefined,
					buyer_note: this.buyer_note.trim() || undefined,
				});
				globalThis.location.assign(
					`${detail_url}?id=${encodeURIComponent(quote.name)}`,
				);
			});
		},
	}));

	Alpine.data('b2b_apply_form', ({ initial_email }) => ({
		company_name: '',
		contact_name: '',
		email: initial_email ?? '',
		phone: '',
		tax_id: '',
		notes: '',
		busy: false,
		error: '',
		result: null,

		async submit() {
			if (this.busy) return;
			await save_change(this, async () => {
				this.result = await b2b_post('apply_for_b2b', {
					company_name: this.company_name.trim(),
					contact_name: this.contact_name.trim(),
					email: this.email.trim() || undefined,
					phone: this.phone.trim() || undefined,
					tax_id: this.tax_id.trim() || undefined,
					notes: this.notes.trim() || undefined,
				});
				this.$nextTick(() => this.$refs.result_box?.focus());
			});
		},
	}));

	Alpine.data(
		'b2b_quote_actions',
		({
			quote_name,
			initial_po,
			require_po = false,
			po_error_message = 'Please enter a PO number to accept this quote.',
		}) => ({
			po_no: initial_po ?? '',
			decline_reason: '',
			show_decline: false,
			busy: false,
			error: '',

			async accept() {
				if (this.busy) return;
				if (require_po && !this.po_no.trim()) {
					this.error = po_error_message;
					this.$refs.po_input?.focus();
					return;
				}
				await save_change_and_leave(
					this,
					async () => {
						const res = await b2b_post('accept_quote', {
							quote_name,
							po_no: this.po_no.trim() || undefined,
						});
						globalThis.location.assign(res.order_link);
					},
					'accept',
				);
				if (this.error && /PO/i.test(this.error)) {
					this.$refs.po_input?.focus();
				}
			},

			async decline() {
				if (this.busy) return;
				await save_change(
					this,
					async () => {
						await b2b_post('decline_quote', {
							quote_name,
							reason: this.decline_reason.trim() || undefined,
						});
						globalThis.location.reload();
					},
					'decline',
				);
			},
		}),
	);

	Alpine.data('b2b_quick_order', ({ quote_detail_url, can_request_quote }) => ({
		query: '',
		items: [],
		selected: {},
		show_selected_only: false,
		currency: '',
		page: 1,
		has_more: false,
		loading: true,
		loading_more: false,
		busy: false,
		load_error: '',
		error: '',
		search_seq: 0,
		can_request_quote,

		async init() {
			await this.search();
		},

		async search() {
			const seq = ++this.search_seq;
			this.page = 1;
			this.loading = true;
			this.load_error = '';
			try {
				const data = await b2b_get('get_quick_order_items', {
					query: this.query.trim() || undefined,
					page: 1,
					page_size: 40,
				});
				if (seq !== this.search_seq) return;
				this.items = data?.items ?? [];
				this.currency = data?.currency || this.currency;
				this.has_more = Boolean(data?.has_more);
			} catch (error) {
				if (seq !== this.search_seq) return;
				this.load_error = error.message;
			} finally {
				if (seq === this.search_seq) this.loading = false;
			}
		},

		async load_more() {
			if (this.loading_more || !this.has_more) return;
			this.loading_more = true;
			this.load_error = '';
			try {
				const next_page = this.page + 1;
				const data = await b2b_get('get_quick_order_items', {
					query: this.query.trim() || undefined,
					page: next_page,
					page_size: 40,
				});
				const seen = new Set(this.items.map((item) => item.item_code));
				const appended = (data?.items ?? []).filter(
					(item) => !seen.has(item.item_code),
				);
				this.items = [...this.items, ...appended];
				this.page = next_page;
				this.has_more = Boolean(data?.has_more);
			} catch (error) {
				this.load_error = error.message;
			} finally {
				this.loading_more = false;
			}
		},

		get visible_items() {
			return this.show_selected_only
				? Object.values(this.selected)
				: this.items;
		},

		qty_of(item_code) {
			return this.selected[item_code]?.qty ?? 0;
		},

		display_title(item) {
			const title = String(item?.title ?? '');
			const variant = String(item?.variant_label ?? '');
			if (!variant) return title;
			const lead = variant.split('/')[0].trim();
			if (lead && title.toLowerCase().endsWith(` - ${lead.toLowerCase()}`)) {
				return title.slice(0, -(lead.length + 3));
			}
			return title;
		},

		set_qty(item, raw) {
			const qty = Math.max(Math.floor(Number(raw) || 0), 0);
			if (qty <= 0) {
				const next = { ...this.selected };
				delete next[item.item_code];
				this.selected = next;
				if (!Object.keys(next).length) this.show_selected_only = false;
				return;
			}
			this.selected = {
				...this.selected,
				[item.item_code]: { ...item, qty },
			};
		},

		step_qty(item, delta) {
			const current = this.qty_of(item.item_code);
			const moq = Math.max(Math.floor(item.min_order_qty || 1), 1);
			if (delta > 0) {
				this.set_qty(item, current === 0 ? moq : current + 1);
			} else if (current <= moq) {
				this.set_qty(item, 0);
			} else {
				this.set_qty(item, current - 1);
			}
		},

		moq_invalid(item) {
			const qty = this.qty_of(item.item_code);
			return qty > 0 && qty < Math.max(Math.floor(item.min_order_qty || 1), 1);
		},

		get selected_lines() {
			return Object.values(this.selected).filter((line) => line.qty > 0);
		},

		get has_moq_errors() {
			return this.selected_lines.some(
				(line) =>
					line.qty > 0 &&
					line.qty < Math.max(Math.floor(line.min_order_qty || 1), 1),
			);
		},

		unit_price(item) {
			const base = Number(item.price || 0);
			const qty = this.qty_of(item.item_code);
			const tiers = item.volume_pricing ?? [];
			if (!qty || !tiers.length) return base;
			const matched = [...tiers]
				.sort((a, b) => Number(a.min_qty) - Number(b.min_qty))
				.reverse()
				.find((t) => qty >= Number(t.min_qty));
			if (!matched) return base;
			if (matched.kind === 'rate' && matched.rate != null) {
				return Number(matched.rate);
			}
			if (matched.kind === 'discount_percentage') {
				return base * (1 - Number(matched.discount_percentage) / 100);
			}
			if (matched.kind === 'discount_amount') {
				return Math.max(base - Number(matched.discount_amount), 0);
			}
			return base;
		},

		line_total(item) {
			return this.qty_of(item.item_code) * this.unit_price(item);
		},

		get selected_count() {
			return this.selected_lines.reduce((sum, line) => sum + line.qty, 0);
		},

		get selected_total() {
			return this.selected_lines.reduce(
				(sum, line) => sum + line.qty * this.unit_price(line),
				0,
			);
		},

		clear_selected() {
			this.selected = {};
			this.show_selected_only = false;
			this.error = '';
		},

		money(amount) {
			return commera.format.money(amount, this.currency);
		},

		async add_to_cart() {
			if (this.busy || !this.selected_lines.length || this.has_moq_errors) {
				return;
			}
			await save_change(
				this,
				async () => {
					await commera.cart.add_lines(
						this.selected_lines.map(({ item_code, qty }) => ({
							item_code,
							qty,
						})),
					);
					this.clear_selected();
					globalThis.dispatchEvent(
						new CustomEvent('open-cart', { detail: { added: true } }),
					);
				},
				'cart',
			);
		},

		async request_quote() {
			if (this.busy || !this.selected_lines.length || this.has_moq_errors) {
				return;
			}
			await save_change_and_leave(
				this,
				async () => {
					const quote = await b2b_post('submit_quote', {
						lines: this.selected_lines.map(({ item_code, qty }) => ({
							item_code,
							qty,
						})),
					});
					globalThis.location.assign(
						`${quote_detail_url}?id=${encodeURIComponent(quote.name)}`,
					);
				},
				'quote',
			);
		},
	}));

	Alpine.data('hero', (slide_count) => ({
		slide: 0,
		selected: false,
		hovered: false,
		focused: false,
		offscreen: false,
		autoplay: false,

		get paused() {
			return this.hovered || this.focused || this.offscreen;
		},

		init() {
			this.$el.addEventListener('commera:block:select', (event) => {
				const slides = [...this.$el.querySelectorAll('[data-commera-block]')];
				const index = slides.indexOf(event.target);
				if (index === -1) return;
				this.slide = index;
				this.selected = true;
			});
			this.$el.addEventListener('commera:block:deselect', () => {
				this.selected = false;
			});
			if (
				slide_count < 2 ||
				matchMedia('(prefers-reduced-motion: reduce)').matches
			) {
				return;
			}
			this.autoplay = true;
			new IntersectionObserver(([entry]) => {
				this.offscreen = !entry.isIntersecting;
			}).observe(this.$el);
			this.$el.addEventListener('animationend', (event) => {
				if (event.animationName !== 'progress' || this.selected) return;
				this.slide = (this.slide + 1) % slide_count;
			});
		},
	}));
});

function b2b_csrf_token() {
	return (
		globalThis.commera_storefront_config?.csrf_token ??
		globalThis.frappe?.csrf_token ??
		''
	);
}

async function b2b_request(url, options = {}) {
	const response = await fetch(url, {
		credentials: 'same-origin',
		...options,
		headers: { Accept: 'application/json', ...(options.headers ?? {}) },
	});
	const body = await response.json().catch(() => null);
	const err = body?.errors?.[0];
	if (!response.ok || err) {
		const raw =
			err?.message ||
			body?.messages?.[0]?.message ||
			response.statusText ||
			'Request failed';
		throw new Error(String(raw).replace(/<[^>]*>/g, '').trim());
	}
	return body?.data ?? null;
}

function b2b_get(method, params = {}) {
	const query = new URLSearchParams();
	for (const [key, value] of Object.entries(params)) {
		if (value !== undefined && value !== null && value !== '') {
			query.set(key, value);
		}
	}
	const qs = query.size ? `?${query}` : '';
	return b2b_request(`/api/v2/method/commera.api.b2b.${method}${qs}`, {
		method: 'GET',
	});
}

function b2b_post(method, params = {}) {
	return b2b_request(`/api/v2/method/commera.api.b2b.${method}`, {
		method: 'POST',
		headers: {
			'Content-Type': 'application/json',
			'X-Frappe-CSRF-Token': b2b_csrf_token(),
		},
		body: JSON.stringify(params),
	});
}

// Prefetch public guest storefront pages on hover or touchstart for instant navigation.
(() => {
	if (typeof document === 'undefined' || typeof location === 'undefined') {
		return;
	}
	// Skip prefetch for signed-in shoppers so hovers never trigger uncached per-user SSR renders.
	const userMatch = (document.cookie || '').match(/(?:^|;\s*)user_id=([^;]+)/);
	if (userMatch && decodeURIComponent(userMatch[1]) !== 'Guest') {
		return;
	}
	const conn = typeof navigator !== 'undefined' ? navigator.connection : null;
	if (conn && (conn.saveData || /(^|-)2g$/.test(conn.effectiveType || ''))) {
		return;
	}

	const prefetched = new Set();
	const MAX_PREFETCHES = 32;
	const LOCALE_PREFIX_RE = /^\/[a-z]{2}(?:-[a-z]{2,4})?(?=\/|$)/i;
	const SKIP_RE =
		/^\/(?:api|app|assets|desk|files|private|cart|checkout|account|b2b|login|signup|logout|track-order|storefront-cart|storefront-login|og-image|commera)\b/i;
	let timer = null;

	function prefetch(href) {
		if (!href || prefetched.size >= MAX_PREFETCHES || prefetched.has(href)) {
			return;
		}
		prefetched.add(href);
		const link = document.createElement('link');
		link.rel = 'prefetch';
		link.as = 'document';
		link.href = href;
		document.head.appendChild(link);
	}

	function resolve_anchor(target) {
		const anchor = target?.closest?.('a[href]');
		if (
			!anchor ||
			anchor.hasAttribute('download') ||
			(anchor.target && anchor.target !== '_self')
		) {
			return null;
		}
		let url;
		try {
			url = new URL(anchor.href, location.href);
		} catch {
			return null;
		}
		if (url.origin !== location.origin) return null;
		if (url.pathname === location.pathname && url.search === location.search) {
			return null;
		}
		const normalizedPath = url.pathname.replace(LOCALE_PREFIX_RE, '') || '/';
		if (SKIP_RE.test(url.pathname) || SKIP_RE.test(normalizedPath)) return null;
		return url.href;
	}

	document.addEventListener(
		'pointerenter',
		(event) => {
			if (event.pointerType === 'touch') return;
			const href = resolve_anchor(event.target);
			if (!href || prefetched.has(href)) return;
			clearTimeout(timer);
			timer = setTimeout(() => prefetch(href), 65);
		},
		true,
	);

	document.addEventListener(
		'pointerleave',
		() => {
			if (timer) {
				clearTimeout(timer);
				timer = null;
			}
		},
		true,
	);

	document.addEventListener(
		'touchstart',
		(event) => {
			const href = resolve_anchor(event.target);
			if (href) prefetch(href);
		},
		{ passive: true, capture: true },
	);
})();

function product_url(product) {
	return commera.url(`/products/${encodeURIComponent(product.handle)}`);
}

function track_add_to_cart({ item_code, price, qty, currency }) {
	const unit_price = Number.parseFloat(price) || 0;
	const quantity = Number(qty) || 1;
	const line_value = unit_price * quantity;

	if (typeof globalThis.fbq === 'function') {
		globalThis.fbq('track', 'AddToCart', {
			content_ids: [item_code],
			content_type: 'product',
			value: line_value,
			currency: currency || globalThis.fb_currency,
		});
	}
	if (typeof globalThis.gtag === 'function') {
		globalThis.gtag('event', 'add_to_cart', {
			currency: currency || globalThis.ga4_currency,
			value: line_value,
			items: [{ item_id: item_code, price: unit_price, quantity }],
		});
	}
	if (typeof globalThis.lsAnalytics?.track === 'function') {
		globalThis.lsAnalytics.track('add_to_cart', {
			item_code,
			qty: quantity,
			value: line_value,
			currency: currency || globalThis.ls_currency,
		});
	}
}

function track_begin_checkout({ lines, value, currency }) {
	const item_codes = lines.map((line) => line.item_code);

	if (typeof globalThis.fbq === 'function') {
		globalThis.fbq('track', 'InitiateCheckout', {
			content_ids: item_codes,
			content_type: 'product',
			num_items: lines.length,
			value,
			currency: currency || globalThis.fb_currency,
		});
	}
	if (typeof globalThis.gtag === 'function') {
		globalThis.gtag('event', 'begin_checkout', {
			currency: currency || globalThis.ga4_currency,
			value,
			items: item_codes.map((item_code) => ({ item_id: item_code })),
		});
	}
	if (typeof globalThis.lsAnalytics?.track === 'function') {
		globalThis.lsAnalytics.track('begin_checkout', {
			value,
			currency: currency || globalThis.ls_currency,
			qty: lines.length,
			items: lines.map((line) => ({
				item_code: line.item_code,
				qty: line.qty,
				price: line.rate,
			})),
		});
	}
}

function track_purchase(order, details = null) {
	const order_name = order?.name;
	if (!order_name) return;
	const dedup_key = `fb_purchase_${order_name}`;
	try {
		if (globalThis.sessionStorage?.getItem(dedup_key)) return;
		globalThis.sessionStorage?.setItem(dedup_key, '1');
	} catch {
		// Private mode can block sessionStorage; still fire the event once.
	}

	const order_value =
		Number.parseFloat(
			details?.rounded_total ||
				details?.grand_total ||
				order.rounded_total ||
				order.grand_total ||
				0,
		) || 0;
	const currency = order.currency || details?.currency;

	// eventID lets Meta dedupe this browser hit against a server-side Purchase.
	if (typeof globalThis.fbq === 'function') {
		globalThis.fbq(
			'track',
			'Purchase',
			{ value: order_value, currency: currency || globalThis.fb_currency },
			{ eventID: order_name },
		);
	}
	if (typeof globalThis.gtag === 'function') {
		globalThis.gtag('event', 'purchase', {
			transaction_id: order_name,
			value: order_value,
			currency: currency || globalThis.ga4_currency,
		});
	}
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

// A Kenyan number as typed on a phone keypad: +254 708 374 149 becomes 0708374149.
function local_mpesa_phone(phone) {
	const digits = (phone ?? '').replace(/\D/g, '');
	if (digits.startsWith('254')) {
		return `0${digits.slice(3).replace(/^0/, '')}`;
	}
	return (phone ?? '').trim();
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

		money(product, from_template = '{0}') {
			// A product the market does not sell has no price.
			if (product.price === null) return '';
			const amount = commera.format.money(product.price, product.currency);
			// A function, as "$" in a price is special in a replacement string.
			return product.price_varies
				? from_template.replace('{0}', () => amount)
				: amount;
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

function get_option_values(variant) {
	return Object.fromEntries(
		(variant?.options ?? []).map((option) => [option.name, option.value]),
	);
}

function format_recipient_summary(attributes) {
	return commera.gift_cards
		.format_recipient_summary(attributes, {
			translate: (text, ...args) => commera.t(text, ...args),
			format_date: (value) => commera.format?.date?.(value, 'medium') || value,
		})
		.replace(' · ', '\n');
}

function format_gift_amount(amount, currency) {
	const precision = Number.isInteger(Number(amount)) ? 0 : undefined;
	return commera.format.money(amount, currency, precision);
}

function is_card_face(product) {
	return Boolean(product?.is_gift_card && !product.image);
}

function gift_card_stage() {
	const can_tilt = matchMedia(
		'(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)',
	);
	return {
		init() {
			this.$watch('price', (price, old_price) => {
				if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
				this.$refs.card_amount?.animate(
					[
						{
							opacity: 0,
							transform: `translateY(${price > old_price ? 40 : -40}%)`,
						},
						{ opacity: 1, transform: 'none' },
					],
					{ duration: 200, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
				);
			});
		},

		tilt(event) {
			if (!can_tilt.matches || event.pointerType !== 'mouse') return;
			const max_degrees = this.is_gifting ? 2 : 4;
			const box = this.$el.getBoundingClientRect();
			const x = (event.clientX - box.left) / box.width - 0.5;
			const y = (event.clientY - box.top) / box.height - 0.5;
			this.$refs.card.style.transform = `perspective(1200px) rotateX(${
				-y * 2 * max_degrees
			}deg) rotateY(${x * 2 * max_degrees}deg)`;
			this.$refs.glare.style.transform = `translate(${x * 100}%, ${y * 100}%)`;
			this.$refs.glare.style.opacity = '1';
		},

		rest() {
			this.$refs.card.style.transform = '';
			this.$refs.glare.style.opacity = '0';
		},
	};
}

function parse_date(iso_date) {
	const [year, month, day] = iso_date.split('-').map(Number);
	return new Date(year, month - 1, day);
}

function format_calendar_date(iso_date, options) {
	const language = document.documentElement.lang || 'en';
	return new Intl.DateTimeFormat(
		`${language}-u-ca-gregory-nu-latn`,
		options,
	).format(parse_date(iso_date));
}

function get_first_weekday() {
	const locale = new Intl.Locale(document.documentElement.lang || 'en');
	return ((locale.getWeekInfo?.() ?? locale.weekInfo)?.firstDay ?? 7) % 7;
}

// Dates are `YYYY-MM-DD`. The component that uses this sets `min_date` and `max_date`,
// and defines `picked_date` and `pick_day`.
const month_calendar = {
	focus_date: '',

	get month_label() {
		return format_calendar_date(this.focus_date, {
			month: 'long',
			year: 'numeric',
		});
	},

	get has_previous_month() {
		return this.focus_date.slice(0, 7) > this.min_date.slice(0, 7);
	},

	get has_next_month() {
		return this.focus_date.slice(0, 7) < this.max_date.slice(0, 7);
	},

	get weekdays() {
		const first_weekday = get_first_weekday();
		return Array.from({ length: 7 }, (_, index) =>
			format_calendar_date(`2023-01-0${1 + ((first_weekday + index) % 7)}`, {
				weekday: 'short',
			}),
		);
	},

	get days() {
		const { local_iso_date } = commera.gift_cards;
		const focused = parse_date(this.focus_date);
		const first = new Date(focused.getFullYear(), focused.getMonth(), 1);
		const last = new Date(focused.getFullYear(), focused.getMonth() + 1, 0);
		const today = local_iso_date(0);
		return Array.from({ length: last.getDate() }, (_, index) => {
			const date = local_iso_date(index, first);
			return {
				date,
				number: index + 1,
				column: index
					? null
					: ((first.getDay() - get_first_weekday() + 7) % 7) + 1,
				label: format_calendar_date(date, { dateStyle: 'full' }),
				disabled: date < this.min_date || date > this.max_date,
				is_today: date === today,
			};
		});
	},

	set_focus_date(date) {
		this.focus_date =
			date < this.min_date
				? this.min_date
				: date > this.max_date
				  ? this.max_date
				  : date;
	},

	show_month(offset) {
		const focused = parse_date(this.focus_date);
		const month = new Date(
			focused.getFullYear(),
			focused.getMonth() + offset,
			1,
		);
		const last_day = new Date(
			month.getFullYear(),
			month.getMonth() + 1,
			0,
		).getDate();
		this.set_focus_date(
			commera.gift_cards.local_iso_date(
				Math.min(focused.getDate(), last_day) - 1,
				month,
			),
		);
	},

	move_day(event) {
		const forward = document.documentElement.dir === 'rtl' ? -1 : 1;
		const steps = {
			ArrowRight: forward,
			ArrowLeft: -forward,
			ArrowDown: 7,
			ArrowUp: -7,
		};
		if (steps[event.key]) {
			this.set_focus_date(
				commera.gift_cards.local_iso_date(
					steps[event.key],
					parse_date(this.focus_date),
				),
			);
		} else if (event.key === 'PageUp' || event.key === 'PageDown') {
			this.show_month(event.key === 'PageUp' ? -1 : 1);
		} else {
			return;
		}
		event.preventDefault();
		this.focus_day();
	},

	focus_day() {
		this.$nextTick(() =>
			this.$refs.days.querySelector(`[data-day="${this.focus_date}"]`)?.focus(),
		);
	},
};

// Spreading would run the getters once and freeze their values.
function with_calendar(component) {
	return Object.defineProperties(
		component,
		Object.getOwnPropertyDescriptors(month_calendar),
	);
}

function gift_card_recipient_form() {
	const gc = commera.gift_cards;
	const max_message_length = gc.MAX_RECIPIENT_MESSAGE_LENGTH;
	return with_calendar({
		send_to_recipient: false,
		recipient_email: '',
		recipient_name: '',
		recipient_message: '',
		send_on: '',
		is_scheduled: false,
		calendar_open: false,
		error: '',
		error_field: '',
		max_message_length,
		min_date: gc.local_iso_date(0),
		max_date: gc.local_iso_date(gc.MAX_SCHEDULE_DAYS),

		init() {
			this.focus_date = this.min_date;
			this.register_recipient_form?.(this);
		},

		schedule(is_scheduled) {
			this.is_scheduled = is_scheduled;
			this.send_on = is_scheduled ? gc.local_iso_date(1) : '';
			this.focus_date = this.send_on || this.min_date;
			this.calendar_open = is_scheduled;
			this.clear_error('send_on');
		},

		get picked_date() {
			return this.send_on;
		},

		get send_on_label() {
			if (!this.send_on) return '';
			return format_calendar_date(this.send_on, {
				weekday: 'short',
				day: 'numeric',
				month: 'long',
				year: 'numeric',
			});
		},

		toggle_calendar() {
			this.calendar_open = !this.calendar_open;
			this.focus_date = this.send_on || this.min_date;
			if (this.calendar_open) this.focus_day();
		},

		close_calendar() {
			this.calendar_open = false;
			this.$refs.send_on.focus();
		},

		pick_day(date) {
			this.send_on = date;
			this.clear_error('send_on');
			this.close_calendar();
		},

		get remaining_chars() {
			return Math.max(
				this.max_message_length - String(this.recipient_message ?? '').length,
				0,
			);
		},

		clear_error(field = '') {
			if (!field || this.error_field === field) {
				this.error = '';
				this.error_field = '';
			}
		},

		fail(field, message) {
			this.error_field = field;
			this.error = message;
			const focus_field = () => this.$refs?.[field]?.focus?.();
			if (typeof this.$nextTick === 'function') {
				this.$nextTick(focus_field);
			} else {
				focus_field();
			}
			return false;
		},

		validate() {
			this.clear_error();
			const check = gc.validate_recipient_draft(this, {
				translate: (text, ...args) => commera.t(text, ...args),
			});
			if (!check.ok) return this.fail(check.field, check.message);
			if (this.send_to_recipient && this.is_scheduled && !this.send_on) {
				return this.fail('send_on', commera.t('Choose a send date.'));
			}
			return true;
		},

		build_attributes() {
			return gc.build_recipient_attributes(this) ?? undefined;
		},
	});
}

function product_form(product) {
	const selected_variant = product.variants.find(
		(variant) => variant.id === product.variant_id,
	);
	return {
		...product,
		selected_options: get_option_values(selected_variant),
		qty: 1,
		image: 0,
		// Add to cart and the wishlist button are separate requests, so each has its own busy.
		busy: false,
		wishlist_busy: false,
		error: '',
		missing_option: false,
		saved: product.in_wishlist,
		add_button_passed: false,
		added: false,
		stock_limit_variant: null,
		recipient_form: null,

		register_recipient_form(form) {
			this.recipient_form = form;
		},

		init() {
			// The root starts under the sticky header and reaches far below the viewport,
			// so the button stops intersecting only once it is hidden above.
			const header_height = document.querySelector('header')?.offsetHeight ?? 0;
			new IntersectionObserver(
				([entry]) => {
					this.add_button_passed = !entry.isIntersecting;
					document.body.classList.toggle('has-buy-bar', this.add_button_passed);
				},
				{ rootMargin: `-${header_height}px 0px 100000px 0px` },
			).observe(this.$refs.add_button);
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

		get variant_options() {
			return commera.product.get_variant_options(product);
		},

		get variant() {
			return commera.product.select_variant(product, this.selected_options);
		},

		get_selected_name(option_index) {
			const option = this.variant_options[option_index];
			const selected_value = this.selected_options[option.name];
			return (
				option.values.find((value) => value.value === selected_value)?.name ??
				''
			);
		},

		is_selected(option_index, value_index) {
			const option = this.variant_options[option_index];
			return (
				this.selected_options[option.name] === option.values[value_index].value
			);
		},

		get_options_through(option_index, value_index) {
			const options = this.variant_options.slice(0, option_index + 1);
			return Object.fromEntries(
				options.map((option, index) => [
					option.name,
					index === option_index
						? option.values[value_index].value
						: this.selected_options[option.name],
				]),
			);
		},

		is_available(option_index, value_index) {
			const wanted = this.get_options_through(option_index, value_index);
			return product.variants.some(
				(variant) =>
					variant.available && commera.product.has_options(variant, wanted),
			);
		},

		select_option(option_index, value_index) {
			const wanted = this.get_options_through(option_index, value_index);
			const exact = commera.product.select_variant(product, {
				...this.selected_options,
				...wanted,
			});
			const variant = exact?.available
				? exact
				: product.variants.find(
						(variant) =>
							variant.available && commera.product.has_options(variant, wanted),
				  ) ?? exact;
			this.set_variant(variant);
		},

		set_variant(variant) {
			if (!variant) return;
			this.selected_options = get_option_values(variant);
			const url = new URL(location.href);
			url.searchParams.set('variant', variant.id);
			url.searchParams.delete('size');
			history.replaceState(history.state, '', url);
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

		get price() {
			// A variant the market does not sell has a null price, never another variant's.
			return this.variant ? this.variant.price : product.price;
		},

		get compare_at_price() {
			const compare_at_price = this.variant?.compare_at_price;
			return compare_at_price > this.price ? compare_at_price : null;
		},

		get discount() {
			return Math.round((1 - this.price / this.compare_at_price) * 100);
		},

		money(amount) {
			return amount === null
				? ''
				: commera.format.money(amount, product.currency);
		},

		get is_gifting() {
			return Boolean(this.recipient_form?.send_to_recipient);
		},

		get gift_note() {
			return {
				name: String(this.recipient_form?.recipient_name ?? '').trim(),
				message: String(this.recipient_form?.recipient_message ?? '').trim(),
				send_on: this.recipient_form?.send_on
					? commera.t(
							'Sends on {0}',
							commera.format.date(this.recipient_form.send_on, 'medium'),
					  )
					: '',
			};
		},

		format_denomination(variant) {
			if (!variant) return '';
			if (!this.is_gift_card || variant.price == null) {
				return variant.title ?? '';
			}
			return format_gift_amount(variant.price, product.currency);
		},

		move_image(step, count) {
			this.image = (this.image + step + count) % count;
		},

		scroll_rail_to_image() {
			const gallery = this.$refs.gallery;
			if (!gallery) return;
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
			this.missing_option = !this.variant;
			if (this.missing_option) {
				return;
			}
			if (this.quantity_left !== null && this.qty > this.quantity_left) {
				this.stock_limit_variant = this.variant.id;
				this.qty = Math.max(this.quantity_left, 1);
				if (!this.quantity_left) return;
			}
			if (this.recipient_form && !this.recipient_form.validate()) {
				return;
			}
			const attributes = this.recipient_form?.build_attributes();
			const line = attributes
				? { item_code: this.variant.id, qty: this.qty, attributes }
				: { item_code: this.variant.id, qty: this.qty };
			await this.save(async () => {
				await commera.cart.add_lines([line]);
				track_add_to_cart({
					item_code: this.variant.id,
					price: this.price,
					qty: this.qty,
					currency: product.currency,
				});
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
			this.$el.querySelector(`[data-filter="${this.open}"]`)?.focus();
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

		get applied_gift_cards() {
			const cards =
				this.summary?.applied_gift_cards ?? this.cart?.applied_gift_cards ?? [];
			// Inside checkout, `total` and `is_total_estimated` come from the checkout form.
			return this.is_total_estimated
				? cover_total_with_gift_cards(cards, this.total)
				: cards;
		},

		get dropped_gift_cards() {
			return (
				this.state?.dropped_gift_cards ?? this.cart?.dropped_gift_cards ?? []
			);
		},

		get gift_card_total() {
			if (this.is_total_estimated) {
				return sum_gift_cards(this.applied_gift_cards);
			}
			return Number(
				this.summary?.gift_card_total ?? this.cart?.gift_card_total ?? 0,
			);
		},

		get summary_amount_due() {
			if (this.summary?.amount_due != null) {
				return this.summary.amount_due;
			}
			if (this.cart?.amount_due != null) {
				return this.cart.amount_due;
			}
			return Math.max(
				Math.round(((this.cart?.total ?? 0) - this.gift_card_total) * 100) /
					100,
				0,
			);
		},

		get cart_taxes() {
			return this.summary ? [] : this.cart?.taxes ?? [];
		},

		get tax_summary() {
			return this.summary ? this.summary.tax_summary : this.cart?.tax_summary;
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
			if (!code) return;
			await save_change(
				this,
				async () => {
					const apply = commera.cart.apply_code ?? commera.cart.apply_discount;
					await apply(code);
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

		async remove_gift_card(gift_card_id) {
			await save_change(
				this,
				() => commera.cart.remove_gift_card(gift_card_id),
				`remove_gc:${gift_card_id}`,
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

function round_money(amount) {
	return Math.round(amount * 100) / 100;
}

function cover_total_with_gift_cards(cards, total) {
	let due = total;
	return cards.map((card) => {
		const balance = Number(card.balance ?? card.amount ?? 0);
		const amount = round_money(Math.min(balance, Math.max(due, 0)));
		due -= amount;
		return {
			...card,
			amount,
			remaining_balance: round_money(balance - amount),
		};
	});
}

function sum_gift_cards(cards) {
	return round_money(
		cards.reduce((total, card) => total + Number(card.amount ?? 0), 0),
	);
}

function only_choice(choices) {
	return choices.length === 1 ? choices[0] : '';
}

// `wholesale`: whether this buyer may add a PO number here, and whether the store requires one.
function checkout(config, wholesale = {}) {
	return {
		...market_switch(config.market_switches),
		config,
		wholesale,
		po_no: '',
		// Once the buyer types, a refreshed checkout must not put the saved number back.
		po_edited: false,
		state: null,
		ready: false,
		sign_in_required: false,
		start_tracked: false,
		editing_address: true,
		email: config.email ?? '',
		last_captured_email: '',
		delivery_method: 'ship',
		pickup_location: only_choice(Object.keys(config.pickup_titles ?? {})),
		billing_same: true,
		// Business details print on the tax invoice; they never change a saved address.
		business: { enabled: false, name: '', tax_id: '' },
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
		// The number a method such as M-Pesa charges; it starts as the billing phone.
		payment_phone: '',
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
			this.$watch('payment_method', () => this.prefill_payment_phone());
			globalThis.addEventListener('commera:cart-updated', () => this.refresh());
			globalThis.addEventListener('commera:checkout-updated', (event) =>
				this.show_state(event.detail),
			);
			try {
				this.state = await commera.checkout.refresh();
			} catch (error) {
				this.sign_in_required = error.status === 403;
				this.error = error.message;
			}
			if (this.state) {
				this.restore_state();
			}
			if (!this.restore_market_draft()) {
				this.apply_prefill();
				this.$watch('$store.cart.status', () => this.track_start());
				this.track_start();
			}
			if (!this.editing_address) {
				await this.load_options();
			}
			this.ready = true;
			if (!this.config.is_guest) {
				this.capture_email();
			}
		},

		track_start() {
			const { cart, status } = this.$store.cart;
			if (this.start_tracked || this.sign_in_required || status !== 'ready') {
				return;
			}
			const lines = (cart?.lines ?? []).filter(
				(line) => line.selected && line.available !== false,
			);
			if (!lines.length) return;
			this.start_tracked = true;
			track_begin_checkout({
				lines,
				value: this.state?.summary?.total ?? cart.total,
				currency: this.state?.currency ?? cart.currency,
			});
		},

		async capture_email() {
			const email = (this.email || '').trim().toLowerCase();
			if (
				this.config.is_guest &&
				(!email || email === this.last_captured_email || !email.includes('@'))
			) {
				return;
			}
			if (!this.config.is_guest && this.last_captured_email) {
				return;
			}
			this.last_captured_email = email || '__signed_in__';
			try {
				const response = await fetch(
					'/api/v2/method/commera.api.storefront.abandoned_checkout.capture_checkout_email',
					{
						method: 'POST',
						credentials: 'same-origin',
						headers: {
							'Content-Type': 'application/json',
							'X-Frappe-CSRF-Token':
								globalThis.commera_storefront_config?.csrf_token ??
								globalThis.frappe?.csrf_token ??
								'',
						},
						// The reminder email is written in the page's language.
						body: JSON.stringify({
							_lang: commera.localization.language?.code,
							...(this.config.is_guest && { email }),
						}),
					},
				);
				// A refused capture is tried again on the next change.
				if (!response.ok) this.last_captured_email = '';
			} catch {
				this.last_captured_email = '';
			}
		},

		// The form as the shopper left it in the market they switched from.
		restore_market_draft() {
			const draft = take_market_draft('checkout', this.switches.draft_scope);
			if (!draft) {
				return false;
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
			return true;
		},

		apply_prefill() {
			const prefill = this.config.prefill;
			if (!prefill || !Object.keys(prefill).length) {
				return;
			}
			if (this.config.is_guest && prefill.email && !this.email) {
				this.email = prefill.email;
			}
			// Never overwrite an already-saved checkout address or a preselected saved address.
			const target_kind = this.is_digital_only ? 'billing' : 'shipping';
			if (
				(this.is_digital_only
					? this.state?.billing_address
					: this.state?.shipping_address || this.state?.is_store_pickup) ||
				this.choices[target_kind] !== 'new'
			) {
				return;
			}
			const fields = [
				'first_name',
				'last_name',
				'address_line1',
				'address_line2',
				'city',
				'state',
				'pincode',
			];
			for (const field of fields) {
				if (prefill[field] && !this.forms[target_kind][field]) {
					this.forms[target_kind][field] = prefill[field];
				}
			}
			if (prefill.country) {
				this.forms[target_kind].country = prefill.country;
				this.follow_phone_country(target_kind);
				this.load_address_format(prefill.country);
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
			if (!this.is_digital_only && this.delivery_method !== 'ship') {
				return false;
			}
			const kinds = this.is_digital_only
				? ['billing']
				: this.billing_same
				  ? ['shipping']
				  : ['shipping', 'billing'];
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
			if (!this.po_edited) {
				this.po_no = state.po_no ?? '';
			}
			// Set both ways: an agent can move a checkout from pickup back to delivery.
			if (this.is_digital_only) {
				this.delivery_method = 'ship';
				this.billing_same = true;
				if (state.billing_address) {
					this.restore_address('billing', state.billing_address);
				}
				this.editing_address = !state.billing_address;
			} else {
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
				this.editing_address = !(
					state.is_store_pickup || state.shipping_address
				);
			}
			this.business = state.business
				? {
						enabled: true,
						name: state.business.name ?? '',
						tax_id: state.business.tax_id ?? '',
				  }
				: { enabled: false, name: '', tax_id: '' };
		},

		business_input() {
			const { enabled, name, tax_id } = this.business;
			return enabled
				? { name: name.trim(), tax_id: tax_id.trim().toUpperCase() }
				: null;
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
					this.state = await commera.checkout.refresh();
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
				this.is_digital_only
					? { options: [], reason: 'digital_only' }
					: this.state?.is_store_pickup
					  ? { options: [], reason: 'store_pickup' }
					  : commera.checkout.list_shipping_options(),
				this.available_payment_methods(),
			]);
			this.shipping_options = shipping.options;
			this.shipping_reason = shipping.reason;
			this.show_payment_methods(payment_methods);
			await this.choose_only_shipping_option();
		},

		available_payment_methods() {
			return this.no_payment_due ? [] : commera.checkout.list_payment_methods();
		},

		show_payment_methods(payment_methods) {
			this.payment_methods = payment_methods;
			const ids = payment_methods.map((method) => method.id);
			if (!ids.includes(this.payment_method)) {
				this.payment_method = only_choice(ids);
			}
		},

		async choose_only_shipping_option() {
			const option_id = only_choice(
				this.shipping_options.map((option) => option.id),
			);
			if (!option_id || !this.needs_shipping_option) {
				return;
			}
			try {
				await this.save_shipping_option(option_id);
			} catch {}
		},

		async save_shipping_option(option_id) {
			this.state = await commera.checkout.set_shipping_option(option_id);
			this.show_payment_methods(await this.available_payment_methods());
		},

		address_input(kind) {
			return this.choices[kind] === 'new'
				? { ...this.forms[kind], phone: this.stored_phone(kind) }
				: this.choices[kind];
		},

		async save_address() {
			if (this.busy) return;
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
						this.state = this.is_digital_only
							? await commera.checkout.set_addresses({
									billing_address: this.address_input('billing'),
									shipping_address: undefined,
									email,
									business: this.business_input(),
							  })
							: this.delivery_method === 'pickup'
							  ? await commera.checkout.set_store_pickup({
										warehouse: this.pickup_location,
										email,
										business: this.business_input(),
								  })
							  : await commera.checkout.set_addresses({
										billing_address: this.address_input(
											this.billing_same ? 'shipping' : 'billing',
										),
										shipping_address: this.billing_same
											? undefined
											: this.address_input('shipping'),
										email,
										business: this.business_input(),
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
				() => this.queue(() => this.save_shipping_option(option_id)),
				`shipping:${option_id}`,
			);
			// Saved or refused, the radio now shows the option the server holds.
			this.chosen_shipping_option = null;
			if (!this.error) this.step = null;
		},

		async pay() {
			if (
				this.busy ||
				this.needs_shipping_option ||
				this.delivery_unavailable ||
				this.needs_payment_method
			) {
				return;
			}
			const method = this.no_payment_due ? '' : this.payment_method;
			const expected_total = this.amount_due;
			this.step = 'payment';
			let price_changed = false;
			await save_change_and_leave(
				this,
				() =>
					this.queue(async () => {
						try {
							await this.save_po_number();
							const session = await commera.checkout.start_payment({
								payment_method: method,
								expected_version: this.state.version,
								expected_total,
								payment_phone: this.collects_phone
									? this.payment_phone.trim()
									: undefined,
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

		// Saved on the cart before payment starts, so the order carries it whichever method pays.
		async save_po_number() {
			if (!this.wholesale.po) {
				return;
			}
			const po_no = this.po_no.trim();
			if (this.wholesale.require_po && !po_no) {
				throw new Error(commera.t('Enter your PO number.'));
			}
			if (po_no === (this.state?.po_no ?? '')) {
				return;
			}
			const saved = await commera.wholesale.set_po_number(
				po_no,
				this.state.version,
			);
			this.state.po_no = saved.po_no;
			this.state.version = saved.version;
		},

		get is_digital_only() {
			return Boolean(
				this.state?.digital_only ?? this.$store?.cart?.cart?.digital_only,
			);
		},

		get applied_gift_cards() {
			const cards =
				this.summary?.applied_gift_cards ??
				this.state?.applied_gift_cards ??
				this.$store?.cart?.cart?.applied_gift_cards ??
				[];
			return this.is_total_estimated
				? cover_total_with_gift_cards(cards, this.total)
				: cards;
		},

		// The server's gift card amounts leave out the estimated tax and count shipping not chosen yet.
		get is_total_estimated() {
			return Boolean(this.estimated_tax || this.shipping_pending);
		},

		get applied_gift_card_last4() {
			const card = this.applied_gift_cards[0];
			if (!card) return '';
			return card.last_characters || String(card.masked_code ?? '').slice(-4);
		},

		get gift_card_total() {
			if (this.is_total_estimated) {
				return sum_gift_cards(this.applied_gift_cards);
			}
			return Number(
				this.summary?.gift_card_total ??
					this.state?.gift_card_total ??
					this.$store?.cart?.cart?.gift_card_total ??
					0,
			);
		},

		get no_payment_due() {
			const summary = this.state?.summary;
			if (!summary) return false;
			return (summary.amount_due ?? summary.total) === 0;
		},

		get covered_by_gift_card() {
			return this.no_payment_due && this.gift_card_total > 0;
		},

		get amount_due() {
			if (!this.shipping_pending && this.summary?.amount_due != null) {
				return this.summary.amount_due;
			}
			return Math.max(round_money(this.total - this.gift_card_total), 0);
		},

		get needs_payment_method() {
			return !this.no_payment_due && !this.payment_method;
		},

		get is_cash_on_delivery() {
			if (this.no_payment_due) return false;
			return this.payment_methods.some(
				(method) =>
					method.id === this.payment_method && method.is_cash_on_delivery,
			);
		},

		get collects_phone() {
			if (this.no_payment_due) return false;
			return this.payment_methods.some(
				(method) => method.id === this.payment_method && method.collects_phone,
			);
		},

		get is_payment_phone_missing() {
			return this.collects_phone && !this.payment_phone.trim();
		},

		prefill_payment_phone() {
			if (!this.collects_phone || this.payment_phone) {
				return;
			}
			const address =
				this.state?.billing_address ?? this.state?.shipping_address;
			this.payment_phone = local_mpesa_phone(address?.phone);
		},

		get summary() {
			const summary = this.state?.summary;
			return this.is_cash_on_delivery ? summary?.cash_on_delivery : summary;
		},

		get total() {
			const total =
				(this.summary?.total ?? this.$store.cart.cart?.total ?? 0) +
				(this.estimated_tax?.total ?? 0);
			return this.shipping_pending
				? total - (this.summary?.shipping ?? 0)
				: total;
		},

		get estimated_tax() {
			const has_destination =
				this.state?.is_store_pickup ||
				this.state?.shipping_address ||
				this.state?.billing_address;
			return has_destination || this.summary?.tax_summary?.added
				? null
				: this.$store.cart.cart?.estimated_tax ?? null;
		},

		get shipping_amount() {
			return (this.summary?.shipping_discounts ?? []).reduce(
				(shipping, discount) => shipping + discount.amount,
				this.summary?.shipping ?? 0,
			);
		},

		get needs_shipping_option() {
			return (
				!this.is_digital_only &&
				!this.state?.is_store_pickup &&
				this.shipping_options.length > 0 &&
				!this.state?.shipping_option
			);
		},

		get delivery_unavailable() {
			return (
				!this.is_digital_only &&
				!this.state?.is_store_pickup &&
				this.shipping_reason === 'unavailable'
			);
		},

		get shipping_pending() {
			return (
				!this.is_digital_only &&
				(this.editing_address || this.needs_shipping_option)
			);
		},

		get address_recap() {
			if (!this.is_digital_only && this.state?.is_store_pickup) {
				return this.config.pickup_titles[this.state.store] ?? this.state.store;
			}
			const address =
				(this.is_digital_only
					? this.state?.billing_address
					: this.state?.shipping_address) ?? {};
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

		open_code_input() {
			this.summary_open = true;
			const focus_input = () =>
				document.getElementById('discount-code')?.focus?.();
			if (typeof this.$nextTick === 'function') {
				this.$nextTick(focus_input);
			} else {
				focus_input();
			}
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

function order_receipt(details) {
	if (!details?.payment_receipt) return null;
	return {
		receipt: details.payment_receipt,
		receipt_label: details.payment_receipt_label,
	};
}

function confirmation_status(result, details) {
	const state = details?.payment_state;
	if (result === 'Refunded' || state === 'refunded') return 'refunded';
	if (result === 'Partially Refunded' || state === 'partially_refunded') {
		return 'partially_refunded';
	}
	if (result === 'Paid' || details?.is_paid) return 'paid';
	if (['Not Paid', 'Cancelled', 'Expired'].includes(result)) return 'failed';
	return 'unconfirmed';
}

function order_confirmation(config = {}) {
	return {
		status: config?.order
			? confirmation_status('Paid', config.details)
			: 'checking',
		error: '',
		had_network_error: false,
		reference_id: null,
		poll_timer: null,
		is_cash_on_delivery:
			new URLSearchParams(globalThis.location.search).get('payment_mode') ===
			'COD',
		order: config?.order ?? null,
		details: config?.details ?? null,
		gateway: null,
		payment: order_receipt(config?.details),
		polls: 0,
		max_polls: 25,
		// A new M-Pesa prompt from the failed page; busy is 'same_number' or 'new_number' while it sends.
		resend: { busy: false, error: '' },
		changing_number: false,
		new_phone: '',

		async init() {
			if (this.order) {
				// A confirmation the server rendered with its order never polls, so it counts the purchase here.
				if (this.status === 'paid') track_purchase(this.order, this.details);
				return;
			}
			const params = new URLSearchParams(globalThis.location.search);
			const reference_id =
				params.get('reference_id') ??
				params.get('payment_id') ??
				params.get('session_id');
			if (!reference_id) {
				this.status = 'unconfirmed';
				return;
			}
			this.reference_id = reference_id;
			await this.check(reference_id);
		},

		get is_still_polling() {
			return this.status === 'pending' && this.polls < this.max_polls;
		},

		get could_not_check() {
			return (
				this.status === 'pending' &&
				!this.is_still_polling &&
				this.had_network_error
			);
		},

		get order_discounts() {
			const rows = {};
			for (const discount of this.details?.discounts ?? []) {
				if (discount.discount_class === 'Shipping') continue;
				const label = discount.code || discount.title;
				rows[label] ??= { ...discount, amount: 0 };
				rows[label].amount += Number(discount.amount) || 0;
			}
			return Object.values(rows);
		},

		get shipping_discounts() {
			return (this.details?.discounts ?? []).filter(
				(discount) => discount.discount_class === 'Shipping',
			);
		},

		get shipping_amount() {
			return this.shipping_discounts.reduce(
				(shipping, discount) => shipping + (Number(discount.amount) || 0),
				Number(this.details?.shipping) || 0,
			);
		},

		get payment_mode_label() {
			const mode = this.details?.payment_mode;
			if (!mode) return '';
			if (mode !== 'COD') return mode;
			return this.details.is_store_pickup
				? commera.t('Pay at pickup')
				: commera.t('Cash on delivery');
		},

		async check_again() {
			if (!this.reference_id) {
				return;
			}
			globalThis.clearTimeout?.(this.poll_timer);
			this.poll_timer = null;
			this.polls = 0;
			this.error = '';
			this.had_network_error = false;
			this.status = 'pending';
			await this.check(this.reference_id);
		},

		async check(reference_id) {
			let result;
			try {
				result = await commera.checkout.complete(reference_id);
			} catch (error) {
				// A server error or lost connection says nothing about the payment, so it is asked again.
				if (error.status === 0 || error.status >= 500) {
					this.had_network_error = true;
					this.poll_again(reference_id);
					return;
				}
				if (error.status === 403 || error.status === 404) {
					this.status = 'unconfirmed';
					return;
				}
				this.error = error.message;
				this.status = 'failed';
				return;
			}
			this.had_network_error = false;
			if (result.gateway) {
				this.gateway = result.gateway;
			}
			this.payment = result.payment ?? this.payment;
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
			this.status = confirmation_status(result.status, details);
			if (this.is_refunded || this.status === 'paid') {
				this.payment = order_receipt(details) ?? this.payment;
			}
			if (result.status === 'Paid' && this.status === 'paid' && this.order) {
				track_purchase(this.order, this.details);
			}
		},

		get is_refunded() {
			return this.status === 'refunded' || this.status === 'partially_refunded';
		},

		get collects_phone() {
			return Boolean(this.payment?.collects_phone);
		},

		change_number() {
			this.changing_number = true;
			this.new_phone = this.new_phone || (this.payment?.phone ?? '');
			this.resend.error = '';
		},

		// A stale or expired review sends the shopper back to checkout.
		async send_new_prompt(payment_phone = this.payment?.phone) {
			if (this.status !== 'failed' || this.resend.busy) {
				return;
			}
			if (!this.payment?.reviewed_version) {
				globalThis.location.assign(commera.url('/cart/checkout'));
				return;
			}
			await save_change_and_leave(
				this.resend,
				async () => {
					try {
						const session = await commera.checkout.start_payment({
							payment_method: this.gateway,
							expected_version: this.payment.reviewed_version,
							expected_total: this.payment.amount,
							payment_phone: payment_phone?.trim(),
						});
						globalThis.location.assign(session.redirect_url);
					} catch (error) {
						if (error.exc_type !== 'CheckoutPriceChangedError') {
							throw error;
						}
						globalThis.location.assign(commera.url('/cart/checkout'));
					}
				},
				this.changing_number ? 'new_number' : 'same_number',
			);
		},

		poll_again(reference_id) {
			this.status = 'pending';
			this.polls += 1;
			globalThis.clearTimeout?.(this.poll_timer);
			if (this.polls < this.max_polls) {
				this.poll_timer = setTimeout(() => this.check(reference_id), 3000);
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
			return commera.format.signed_money(amount, this.currency);
		},

		money(amount) {
			return commera.format.money(amount, this.currency);
		},

		recipient_summary(attributes) {
			return format_recipient_summary(attributes);
		},

		get currency() {
			return this.order?.currency ?? this.payment?.currency;
		},
	};
}

function gift_card_view({
	code = '',
	copied_label = 'Gift card code copied',
	copy_error_label = "Couldn't copy. Select the code to copy it manually.",
} = {}) {
	return {
		code,
		copied: false,
		copy_error: '',
		announcement: '',
		_copy_timer: null,

		select_code() {
			const element = this.$refs?.code_el;
			if (!element || typeof globalThis.getSelection !== 'function') return;
			try {
				const selection = globalThis.getSelection();
				const range = document.createRange();
				range.selectNodeContents(element);
				selection?.removeAllRanges();
				selection?.addRange(range);
			} catch {
				// Selection APIs may be unavailable in non-DOM environments.
			}
		},

		announce(message) {
			this.announcement = '';
			const write = () => {
				this.announcement = message;
			};
			if (typeof this.$nextTick === 'function') {
				this.$nextTick(write);
			} else {
				write();
			}
		},

		async copy_code() {
			if (!this.code) return;
			this.copy_error = '';
			let ok = false;
			if (navigator.clipboard?.writeText) {
				try {
					await navigator.clipboard.writeText(this.code);
					ok = true;
				} catch {
					ok = false;
				}
			}
			if (!ok && document.execCommand) {
				const area = document.createElement('textarea');
				area.value = this.code;
				area.setAttribute('readonly', '');
				area.style.position = 'fixed';
				area.style.opacity = '0';
				document.body.appendChild(area);
				area.select();
				try {
					ok = Boolean(document.execCommand('copy'));
				} catch {
					ok = false;
				}
				area.remove();
			}
			if (!ok) {
				this.copied = false;
				this.copy_error = copy_error_label;
				this.select_code();
				this.announce(copy_error_label);
				return;
			}
			this.copied = true;
			this.announce(copied_label);
			globalThis.clearTimeout?.(this._copy_timer);
			this._copy_timer = setTimeout(() => {
				this.copied = false;
			}, 2000);
		},
	};
}

function gift_card_balance_checker() {
	const TONE_CLASSES = {
		success: 'bg-surface-green-2 text-ink-green-8',
		warning: 'bg-surface-amber-2 text-ink-amber-9',
		info: 'bg-surface-blue-2 text-ink-blue-8',
		neutral: 'bg-surface-gray-2 text-ink-gray-7',
	};
	return {
		code: '',
		checked_code: '',
		busy: false,
		error: '',
		result: null,

		normalize_code(value) {
			return String(value ?? '')
				.replace(/[\s-]+/g, '')
				.toUpperCase();
		},

		get is_stale_result() {
			if (!this.result || !this.checked_code) return false;
			return this.normalize_code(this.code) !== this.checked_code;
		},

		get compact_code() {
			const last =
				this.result?.last_characters ||
				String(this.result?.masked_code ?? '').slice(-4);
			return last ? `•••• ${last}` : this.result?.masked_code ?? '';
		},

		get is_partially_spent() {
			const initial = Number(this.result?.initial_value || 0);
			const balance = Number(this.result?.balance || 0);
			return initial > 0 && balance < initial;
		},

		get balance_percent() {
			const initial = Number(this.result?.initial_value || 0);
			if (initial <= 0) return 0;
			const balance = Number(this.result?.balance || 0);
			return Math.min(Math.max((balance / initial) * 100, 0), 100);
		},

		status_label(result) {
			if (!result) return '';
			return result.status_label ?? result.status ?? '';
		},

		status_badge_class(result) {
			return TONE_CLASSES[result?.status_tone] ?? TONE_CLASSES.neutral;
		},

		format_expiry(template) {
			const value =
				this.result?.formatted_expires_on || this.result?.expires_on || '';
			return value ? String(template || '').replace('{0}', value) : '';
		},

		on_code_input() {
			this.error = '';
			if (!this.code.trim()) {
				this.result = null;
				this.checked_code = '';
			}
		},

		async lookup() {
			const clean = this.code.trim();
			if (!clean || this.busy) return;
			await save_change(this, async () => {
				try {
					this.result = await commera.gift_cards.check_balance(clean);
					this.checked_code = this.normalize_code(clean);
				} catch (error) {
					this.result = null;
					this.checked_code = '';
					throw error;
				}
			});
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

		is_over_stock(line) {
			const available = line.quantity_available;
			return (
				line.available !== false &&
				available != null &&
				this.quantity_of(line.item_code) > Math.floor(available)
			);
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

		recipient_summary(attributes) {
			return format_recipient_summary(attributes);
		},

		product_url,
	});

	Alpine.data('typeahead', typeahead);
	Alpine.data('product_form', product_form);
	Alpine.data('gift_card_stage', gift_card_stage);
	Alpine.data('gift_card_recipient_form', gift_card_recipient_form);
	Alpine.data('listing_filters', listing_filters);
	Alpine.data('accordion', accordion);
	Alpine.data('order_summary', order_summary);
	Alpine.data('checkout', checkout);
	Alpine.data('order_confirmation', order_confirmation);
	Alpine.data('cart_link', cart_link);
	Alpine.data('gift_card_view', gift_card_view);
	Alpine.data('gift_card_balance_checker', gift_card_balance_checker);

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

	Alpine.data('wholesale_application', () => ({
		...form_state(),
		company_name: '',
		notes: '',
		submitted: false,

		async apply() {
			await this.submit(async () => {
				await commera.wholesale.apply({
					company_name: this.company_name.trim(),
					notes: this.notes.trim(),
				});
				this.submitted = true;
				this.$nextTick(() => this.$refs.done?.focus());
			});
		},
	}));

	Alpine.data('cart_quote_request', (detail_url) => ({
		...form_state(),
		open: false,
		po_no: '',
		needed_by: '',
		buyer_note: '',

		toggle(event) {
			this.open = !this.open;
			this.error = '';
			const from_keyboard = !event || event.detail === 0;
			this.$nextTick(() => {
				if (this.open && from_keyboard) this.$refs.po?.focus();
				else if (!this.open && from_keyboard) this.$refs.trigger?.focus();
			});
		},

		close() {
			this.open = false;
			this.error = '';
			this.$nextTick(() => this.$refs.trigger?.focus());
		},

		async send() {
			if (this.busy) return;
			this.saved = false;
			await save_change_and_leave(this, async () => {
				const data = await commera.wholesale.request_quote({
					po_no: this.po_no.trim() || undefined,
					needed_by: this.needed_by || undefined,
					buyer_note: this.buyer_note.trim() || undefined,
				});
				window.location.href = `${detail_url}?id=${encodeURIComponent(
					data.name,
				)}`;
			});
		},
	}));

	Alpine.data('quote_review_pay', (config) => ({
		...form_state(),
		quote_name: config.quote_name,
		no_payment_due: Boolean(config.no_payment_due),
		payment_methods: config.payment_methods || [],
		payment_method:
			config.payment_methods?.length === 1 ? config.payment_methods[0].id : '',
		po_no: config.po_no || '',
		require_po: Boolean(config.require_po),
		payment_phone: '',
		addresses: config.addresses || [],
		selected_address: config.addresses?.[0]?.name || '',
		adding_address: Boolean(config.needs_address && !config.addresses?.length),
		form: { country: config.default_country || '' },
		needs_address: Boolean(config.needs_address),
		summary: config.summary || {},
		currency: config.currency,
		fallback_total: config.grand_total,
		field_error: '',
		show_decline: false,
		decline_reason: '',

		get address_pending() {
			return (
				this.needs_address && (this.adding_address || !this.selected_address)
			);
		},

		add_address() {
			this.clear_error();
			this.adding_address = true;
			this.$nextTick(() =>
				this.$refs.addressForm.querySelector('input')?.focus(),
			);
		},

		close_address() {
			this.clear_error();
			this.adding_address = false;
			this.$nextTick(() => this.$refs.addressPicker?.focus());
		},

		async save_address() {
			if (this.busy) return;
			this.field_error = 'address';
			await this.submit(async () => {
				const saved = await commera.account.save_address(this.form);
				const label = [saved.address_line1, saved.city, saved.country]
					.filter(Boolean)
					.join(', ');
				this.addresses = [
					...this.addresses.filter((address) => address.name !== saved.name),
					{ name: saved.name, label },
				];
				this.selected_address = saved.name;
				this.form = { country: saved.country };
				this.close_address();
			}, 'address');
		},

		get selected_method() {
			return (
				this.payment_methods.find((m) => m.id === this.payment_method) || null
			);
		},

		get is_cod() {
			return Boolean(this.selected_method?.is_cod);
		},

		get collects_phone() {
			return Boolean(this.selected_method?.collects_phone);
		},

		get payable_total() {
			if (this.is_cod && this.summary?.cash_on_delivery) {
				return this.summary.cash_on_delivery.total ?? this.summary.total;
			}
			return this.summary?.total ?? this.fallback_total;
		},

		money(amount) {
			const value = amount ?? this.fallback_total;
			return commera.format?.money
				? commera.format.money(value, this.currency)
				: `${this.currency} ${Number(value || 0).toFixed(2)}`;
		},

		clear_error(field = '') {
			if (!field || this.field_error === field) {
				this.error = '';
				this.field_error = '';
			}
		},

		toggle_decline() {
			this.show_decline = !this.show_decline;
			this.clear_error();
			this.$nextTick(() => {
				if (this.show_decline) {
					(this.$refs.declineReason || this.$refs.declineConfirm)?.focus();
				} else {
					this.$refs.declineTrigger?.focus();
				}
			});
		},

		close_decline() {
			this.show_decline = false;
			this.clear_error();
			this.$nextTick(() => this.$refs.declineTrigger?.focus());
		},

		async pay() {
			if (this.busy || this.address_pending) return;
			this.clear_error();
			if (!this.no_payment_due && !this.payment_method) {
				this.field_error = 'payment';
				this.error = commera.t('Choose a payment method to continue.');
				this.$nextTick(() =>
					this.$refs.paymentMethods?.querySelector('input')?.focus(),
				);
				return;
			}
			if (this.collects_phone && !this.payment_phone.trim()) {
				this.field_error = 'phone';
				this.error = commera.t('Enter your M-Pesa phone number to continue.');
				this.$nextTick(() => this.$refs.paymentPhone?.focus());
				return;
			}
			if (this.require_po && !this.po_no.trim()) {
				this.field_error = 'po';
				this.error = commera.t(
					'Enter a purchase order number before placing your order.',
				);
				this.$nextTick(() => this.$refs.poInput?.focus());
				return;
			}
			this.saved = false;
			await save_change_and_leave(
				this,
				async () => {
					const data = await commera.wholesale.start_quote_payment({
						quote_name: this.quote_name,
						payment_mode: this.payment_method,
						po_no: this.po_no.trim(),
						expected_total: this.payable_total,
						payment_phone: this.collects_phone
							? this.payment_phone.trim()
							: undefined,
						billing_address:
							this.needs_address && !config.has_billing
								? this.selected_address
								: undefined,
						shipping_address:
							this.needs_address && !config.has_shipping
								? this.selected_address
								: undefined,
					});
					window.location.href = data.order_url;
				},
				'pay',
			);
		},

		async decline() {
			if (this.busy) return;
			await this.submit(async () => {
				await commera.wholesale.decline_quote({
					quote_name: this.quote_name,
					reason: this.decline_reason.trim() || undefined,
				});
				window.location.reload();
			}, 'decline');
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
		confirming_delete: null,

		init() {
			this.form = take_market_draft('address_book', this.switches.draft_scope);
		},

		edit(address = {}) {
			this.error = '';
			this.market_offer = null;
			this.confirming_delete = null;
			this.form = { country: this.default_country, ...address };
		},

		close() {
			this.error = '';
			this.market_offer = null;
			this.form = null;
		},

		ask_remove(address) {
			this.error = '';
			this.confirming_delete = address.name;
		},

		cancel_remove() {
			this.confirming_delete = null;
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
			try {
				await this.submit(async () => {
					await commera.account.delete_address(address.name);
					this.addresses = this.addresses.filter(
						(entry) => entry.name !== address.name,
					);
				}, `remove:${address.name}`);
			} finally {
				this.confirming_delete = null;
			}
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
			labels = {},
		}) => ({
			...form_state(),
			returnable_items,
			reasons_list: reasons,
			pending_items,
			returned_items,
			labels,
			confirm_cancel: false,
			show_return: false,
			just_submitted_return: false,
			return_error: '',
			cancel_error: '',
			selected: [],
			reasons: {},
			comments: {},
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

			label_for(key, fallback, ...args) {
				let template = this.labels?.[key] || fallback;
				for (let idx = 0; idx < args.length; idx += 1) {
					template = template.replaceAll(`{${idx}}`, String(args[idx] ?? ''));
				}
				return template;
			},

			format_title(title) {
				return String(title ?? '')
					.replaceAll(' — ', '\u00a0— ')
					.replaceAll(' - ', '\u00a0- ');
			},

			get has_varying_return_dates() {
				const dates = new Set(
					this.returnable_items
						.map((item) => item.return_by_label)
						.filter(Boolean),
				);
				return dates.size > 1;
			},

			get all_selected() {
				return (
					this.returnable_items.length > 0 &&
					this.selected.length === this.returnable_items.length
				);
			},

			get selected_unit_count() {
				return this.returnable_items.reduce((sum, item) => {
					if (!this.selected.includes(item.item_code)) return sum;
					return sum + Number(this.return_qtys[item.item_code] || item.max_qty);
				}, 0);
			},

			get selected_count_label() {
				const count = this.selected_unit_count;
				if (count === 1) return this.label_for('one_unit', '1 unit');
				return this.label_for('many_units', '{0} units', count);
			},

			scroll_into_view(el) {
				if (!el || typeof el.scrollIntoView !== 'function') return;
				const reduced = globalThis.matchMedia?.(
					'(prefers-reduced-motion: reduce)',
				)?.matches;
				el.scrollIntoView({
					behavior: reduced ? 'instant' : 'smooth',
					block: 'nearest',
				});
			},

			toggle_select_all() {
				if (this.busy) return;
				this.return_error = '';
				this.selected = this.all_selected
					? []
					: this.returnable_items.map((item) => item.item_code);
			},

			toggle_return() {
				if (this.busy) return;
				this.return_error = '';
				this.cancel_error = '';
				this.show_return = !this.show_return;
				this.confirm_cancel = false;
				if (this.show_return) {
					if (
						this.returnable_items.length === 1 &&
						this.selected.length === 0
					) {
						this.selected = [this.returnable_items[0].item_code];
					}
					this.$nextTick(() => {
						this.$refs.returnHeading?.focus({ preventScroll: true });
						this.scroll_into_view(this.$refs.returnPanel);
					});
				}
			},

			close_return() {
				if (this.busy) return;
				this.return_error = '';
				this.show_return = false;
				this.$nextTick(() => this.$refs.returnTrigger?.focus());
			},

			toggle_cancel() {
				if (this.busy) return;
				this.cancel_error = '';
				this.return_error = '';
				this.confirm_cancel = !this.confirm_cancel;
				this.show_return = false;
				if (this.confirm_cancel) {
					this.$nextTick(() => {
						this.$refs.cancelHeading?.focus({ preventScroll: true });
						this.scroll_into_view(this.$refs.cancelPanel);
					});
				}
			},

			close_cancel() {
				if (this.busy) return;
				this.cancel_error = '';
				this.confirm_cancel = false;
				this.$nextTick(() => this.$refs.cancelTrigger?.focus());
			},

			handle_escape(event) {
				if (this.busy) return;
				const tag = event?.target?.tagName;
				if (
					tag === 'SELECT' ||
					tag === 'TEXTAREA' ||
					(tag === 'INPUT' &&
						event.target.type !== 'checkbox' &&
						event.target.type !== 'radio')
				) {
					return;
				}
				if (this.show_return) this.close_return();
				else if (this.confirm_cancel) this.close_cancel();
			},

			is_package_fully_returnable(codes) {
				if (!Array.isArray(codes) || !codes.length) return false;
				const available = new Set(
					this.returnable_items.map((item) => item.item_code),
				);
				return codes.every((code) => available.has(code));
			},

			step_return_qty(code, delta, max_qty) {
				if (this.busy) return;
				this.return_error = '';
				const current = Number(this.return_qtys[code] || max_qty);
				const next = Math.min(Math.max(current + delta, 1), max_qty);
				this.return_qtys[code] = next;
			},

			item_unit_refund(item) {
				return Number(item.refund_per_unit ?? item.rate ?? 0);
			},

			item_refund_amount(item) {
				const qty = Number(this.return_qtys[item.item_code] || item.max_qty);
				return qty * this.item_unit_refund(item);
			},

			format_money(amount) {
				return commera.format?.money
					? commera.format.money(amount, currency)
					: `${currency} ${Number(amount || 0).toFixed(2)}`;
			},

			get estimated_refund_html() {
				const amount = this.returnable_items.reduce((sum, item) => {
					if (!this.selected.includes(item.item_code)) return sum;
					return sum + this.item_refund_amount(item);
				}, 0);
				return this.format_money(amount);
			},

			async copy_text(key, value, label = '') {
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
					this.announce(
						this.label_for('copy_failed', 'Could not copy automatically'),
					);
					return;
				}
				this.copied_key = key;
				this.announce(label || this.label_for('copied', 'Copied'));
				clearTimeout(this._copy_timer);
				this._copy_timer = setTimeout(() => {
					if (this.copied_key === key) this.copied_key = null;
				}, 2000);
			},

			async cancel() {
				this.cancel_error = '';
				this.busy = true;
				leaving_states.add(this);
				try {
					await commera.orders.cancel(name);
					location.reload();
				} catch (error) {
					this.cancel_error =
						error?.message ||
						this.label_for(
							'cancel_error_fallback',
							'Could not cancel this order. Please try again.',
						);
					this.busy = false;
					leaving_states.delete(this);
				}
			},

			async request_return() {
				this.return_error = '';
				this.busy = true;
				try {
					const result = await commera.orders.request_return(
						name,
						this.selected.map((item_code) => ({
							item_code,
							qty: this.return_qtys[item_code],
							reason: this.reasons[item_code],
							comment: (this.comments[item_code] || '').trim(),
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
					this.just_submitted_return = true;
					this.announce(
						this.label_for('return_submitted', 'Return request submitted'),
					);
					this.$nextTick(() => this.$refs.returnSubmitted?.focus());
				} catch (error) {
					this.return_error =
						error?.message ||
						this.label_for(
							'return_error_fallback',
							'Could not submit your return request. Please try again.',
						);
				} finally {
					this.busy = false;
				}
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

function can_edit_theme() {
	return (
		globalThis.top === globalThis.self &&
		/(?:^|;\s*)system_user=yes/.test(document.cookie)
	);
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
		/^\/(?:api|app|assets|desk|files|private|cart|checkout|account|login|signup|logout|track-order|storefront-cart|storefront-login|og-image|commera)\b/i;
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

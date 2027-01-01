import { type CommeraWebhookEvent, get_invalidation_targets } from "@commera/sdk/webhooks";

interface CacheEntry<T> {
	value: T;
	tags: Set<string>;
	expires_at: number;
}

const DEFAULT_TTL_MS = 60_000;
const MAX_ENTRIES = 500;

export class StorefrontCache {
	private readonly entries = new Map<string, CacheEntry<unknown>>();
	private readonly tag_index = new Map<string, Set<string>>();

	get size(): number {
		return this.entries.size;
	}

	async get_or_load<T>(
		key: string,
		tags: readonly string[],
		loader: () => Promise<T>,
		ttl_ms: number = DEFAULT_TTL_MS,
	): Promise<{ value: T; cache_hit: boolean }> {
		const now = Date.now();
		const existing = this.entries.get(key);
		if (existing && existing.expires_at > now) {
			return { value: existing.value as T, cache_hit: true };
		}
		if (existing) {
			this.delete_key(key);
		}

		const value = await loader();
		this.set(key, value, tags, ttl_ms);
		return { value, cache_hit: false };
	}

	set<T>(key: string, value: T, tags: readonly string[], ttl_ms: number = DEFAULT_TTL_MS): void {
		if (this.entries.has(key)) {
			this.delete_key(key);
		}
		while (this.entries.size >= MAX_ENTRIES) {
			const oldest = this.entries.keys().next().value;
			if (!oldest) {
				break;
			}
			this.delete_key(oldest);
		}

		const tag_set = new Set(tags);
		this.entries.set(key, { value, tags: tag_set, expires_at: Date.now() + ttl_ms });
		for (const tag of tag_set) {
			let keys = this.tag_index.get(tag);
			if (!keys) {
				keys = new Set();
				this.tag_index.set(tag, keys);
			}
			keys.add(key);
		}
	}

	invalidate_tags(tags: readonly string[]): number {
		const keys_to_drop = new Set<string>();
		for (const tag of tags) {
			const keys = this.tag_index.get(tag);
			if (!keys) {
				continue;
			}
			for (const key of keys) {
				keys_to_drop.add(key);
			}
		}
		for (const key of keys_to_drop) {
			this.delete_key(key);
		}
		return keys_to_drop.size;
	}

	invalidate_event(event: CommeraWebhookEvent): { tags: string[]; cleared_entries: number } {
		const targets = get_invalidation_targets(event);
		const tags = new Set<string>();

		for (const handle of targets.products) {
			tags.add(`product:${handle}`);
		}
		for (const handle of targets.collections) {
			tags.add(`collection:${handle}`);
		}
		for (const route of targets.pages) {
			tags.add(`page:${route}`);
		}
		if (targets.shop) {
			tags.add("shop");
		}
		if (targets.products_index) {
			tags.add("products-index");
		}
		if (targets.collections_index) {
			tags.add("collections-index");
		}
		if (targets.all_products) {
			tags.add("products");
		}
		if (targets.all_collections) {
			tags.add("collections");
		}
		if (targets.all_pages) {
			tags.add("pages");
		}

		const tag_list = [...tags];
		return { tags: tag_list, cleared_entries: this.invalidate_tags(tag_list) };
	}

	clear(): void {
		this.entries.clear();
		this.tag_index.clear();
	}

	private delete_key(key: string): void {
		const entry = this.entries.get(key);
		if (!entry) {
			return;
		}
		this.entries.delete(key);
		for (const tag of entry.tags) {
			const keys = this.tag_index.get(tag);
			if (!keys) {
				continue;
			}
			keys.delete(key);
			if (keys.size === 0) {
				this.tag_index.delete(tag);
			}
		}
	}
}

export const storefront_cache = new StorefrontCache();

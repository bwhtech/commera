import type { CommeraTransport, RequestContext } from "../transport.js";
import type { Collection } from "../types/catalog.js";

export interface CollectionsResource {
	get_list(context?: RequestContext): Promise<Collection[]>;
	get(handle: string, context?: RequestContext): Promise<Collection>;
}

export function create_collections_resource(transport: CommeraTransport): CollectionsResource {
	return {
		get_list(context) {
			return transport.get<Collection[]>("collections.get_collections", undefined, context);
		},
		get(handle, context) {
			return transport.get<Collection>("collections.get_collection", { handle }, context);
		},
	};
}

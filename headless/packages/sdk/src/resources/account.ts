import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	CustomerAddress,
	CustomerProfile,
	OrderListParams,
	SaveAddressInput,
	ShopperOrderDetail,
	ShopperOrderPage,
	UpdateProfileInput,
} from "../types/account.js";

export interface AccountResource {
	get_profile(context?: RequestContext): Promise<CustomerProfile>;
	update_profile(input: UpdateProfileInput, context?: RequestContext): Promise<CustomerProfile>;
	list_addresses(context?: RequestContext): Promise<CustomerAddress[]>;
	save_address(address: SaveAddressInput, context?: RequestContext): Promise<CustomerAddress>;
	delete_address(name: string, context?: RequestContext): Promise<void>;
	list_orders(params?: OrderListParams, context?: RequestContext): Promise<ShopperOrderPage>;
	get_order(name: string, key?: string, context?: RequestContext): Promise<ShopperOrderDetail>;
}

export function create_account_resource(transport: CommeraTransport): AccountResource {
	return {
		get_profile(context) {
			return transport.get<CustomerProfile>("account.get_profile", undefined, context);
		},
		update_profile(input, context) {
			return transport.post<CustomerProfile>(
				"account.update_profile",
				{
					first_name: input.first_name,
					last_name: input.last_name,
					phone: input.phone,
				},
				context,
			);
		},
		list_addresses(context) {
			return transport.get<CustomerAddress[]>("account.list_addresses", undefined, context);
		},
		save_address(address, context) {
			return transport.post<CustomerAddress>("account.save_address", { address }, context);
		},
		async delete_address(name, context) {
			await transport.post<null>("account.delete_address", { name }, context);
		},
		list_orders(params, context) {
			return transport.get<ShopperOrderPage>(
				"account.list_orders",
				params ? { page: params.page, page_size: params.page_size } : undefined,
				context,
			);
		},
		get_order(name, key, context) {
			return transport.get<ShopperOrderDetail>("account.get_order", { name, key }, context);
		},
	};
}

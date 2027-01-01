import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	OrderTracking,
	ReturnItemInput,
	ReturnOptions,
	SendOrderLinkInput,
	ShopperOrderDetail,
} from "../types/account.js";

export interface OrdersResource {
	cancel(name: string, context?: RequestContext): Promise<ShopperOrderDetail>;
	get_return_options(name: string, context?: RequestContext): Promise<ReturnOptions>;
	request_return(
		name: string,
		items: readonly ReturnItemInput[],
		context?: RequestContext,
	): Promise<ReturnOptions>;
	get_invoice_url(name: string, context?: RequestContext): Promise<string | null>;
	get_tracking(name: string, key?: string, context?: RequestContext): Promise<OrderTracking>;
	send_order_link(input: SendOrderLinkInput, context?: RequestContext): Promise<string>;
}

export function create_orders_resource(transport: CommeraTransport): OrdersResource {
	return {
		cancel(name, context) {
			return transport.post<ShopperOrderDetail>("orders.cancel_order", { name }, context);
		},
		get_return_options(name, context) {
			return transport.get<ReturnOptions>("orders.get_return_options", { name }, context);
		},
		request_return(name, items, context) {
			return transport.post<ReturnOptions>("orders.request_return", { name, items }, context);
		},
		async get_invoice_url(name, context) {
			const path = await transport.get<string | null>("orders.get_invoice_url", { name }, context);
			return path ? transport.asset_url(path) : null;
		},
		get_tracking(name, key, context) {
			return transport.get<OrderTracking>("orders.get_order_tracking", { name, key }, context);
		},
		send_order_link(input, context) {
			return transport.post<string>(
				"orders.send_order_link",
				{ order_number: input.order_number, email: input.email },
				context,
			);
		},
	};
}

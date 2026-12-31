frappe.ui.form.on('Sales Order', {
	async refresh(frm) {
		// Remove existing button to avoid duplication
		frm.clear_custom_buttons();
		if (frm.doc.docstatus === 0) {
			return;
		}

		const r = await get_refund_status(frm.doc.name);
		if (!r || !r.can_refund || !r.can_record_payment) {
			return;
		}

		frm.add_custom_button(__('Refund'), () => {
			const d = new frappe.ui.Dialog({
				title: 'Refund Options',
				fields: [
					{
						fieldname: 'original_amount',
						label: !r.only_charges
							? 'Refund Original Amount'
							: 'Refund Charges',
						fieldtype: 'Check',
						default: 1,
						read_only: 1,
					},
					...(!r.only_charges && frm.doc.total_taxes_and_charges
						? [
								{
									fieldname: 'refund_charges',
									label: 'Refund Charges',
									fieldtype: 'Check',
									default: 1,
									change: () => {
										const checked = d.get_value('refund_charges');
										const new_amount = checked
											? r.refundable_amount
											: frm.doc.net_total - r.amount_refunded;

										d.set_value('refund_amount', new_amount);
									},
								},
						  ]
						: []),
					{
						fieldname: 'refund_amount',
						label: 'Refund Amount',
						fieldtype: 'Currency',
						options: r.currency,
						precision: r.precision,
						default: r.refundable_amount ? r.refundable_amount : frm.doc.total,
						reqd: 1,
						change: () => {
							const value = d.get_value('refund_amount');
							const max = r.refundable_amount;
							if (value <= 0) {
								frappe.msgprint(
									__('Min refund amount should be greater than 0'),
								);
								if (!r.only_charges) {
									d.set_value('refund_charges', 0);
								}
								d.set_value('refund_amount', max);
							}
							if (value > max) {
								frappe.msgprint(__('Max refund amount is {0}', [max]));
								if (!r.only_charges) {
									d.set_value('refund_charges', 1);
								}

								d.set_value('refund_amount', max);
							}
						},
					},
				],
				primary_action_label: 'Proceed with Refund',
				primary_action(values) {
					const amount = values.refund_amount;
					const max = r.refundable_amount || frm.doc.grand_total;

					if (amount < 0 || amount > max) {
						frappe.msgprint(
							__('Refund amount must be between 0 and {0}.', [max]),
						);
						return;
					}

					d.hide();
					confirm_and_process_refund(frm, amount, r);
				},
			});

			d.show();
		});
	},
});

async function get_refund_status(order_id) {
	try {
		const res = await frappe.call({
			method: 'commera.api.admin.refunds.get_sales_order_refund_status',
			args: { order_id },
		});
		return res.message;
	} catch (err) {
		return;
	}
}

async function confirm_and_process_refund(frm, amount, review) {
	const displayed = format_currency(amount, review.currency, review.precision);
	const message = review.manual
		? __(
				'Have you already returned {0} to the customer? This only records the refund.',
				[displayed],
		  )
		: __('Refund {0} to the customer?', [displayed]);
	frappe.confirm(message, async () => {
		const response = await frappe.call({
			method: 'commera.api.admin.refunds.create_order_refund',
			error: () => frm.reload_doc(),
			args: {
				order_id: frm.doc.name,
				amount: amount,
				expected_version: review.version,
			},
		});

		const payment_entry = response.message?.payment_entry;
		if (payment_entry) {
			frappe.msgprint(
				__(
					"Refund Payment Entry <a href='/app/payment-entry/{0}'>{1}</a> created",
					[payment_entry, payment_entry],
				),
			);
			frm.reload_doc();
		}
	});
}

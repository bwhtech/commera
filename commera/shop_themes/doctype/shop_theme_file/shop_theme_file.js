frappe.ui.form.on('Shop Theme File', {
	refresh(frm) {
		const mode = { html: 'Jinja', json: 'JSON', css: 'CSS' }[
			(frm.doc.path || '').split('.').pop()
		];
		if (mode) frm.set_df_property('content', 'options', mode);
	},
});

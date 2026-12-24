frappe.ui.form.on('Shop Theme File', {
	setup(frm) {
		frm.set_query('parent_shop_theme_file', () => ({
			filters: { theme: frm.doc.theme, is_group: 1 },
		}));
	},
	refresh(frm) {
		const mode = { html: 'Jinja', json: 'JSON', css: 'CSS' }[
			(frm.doc.path || '').split('.').pop()
		];
		if (mode) frm.set_df_property('content', 'options', mode);
	},
});

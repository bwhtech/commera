from frappe.model.document import Document

LINK_FIELDS = ("site", "team", "server_url", "linked_on", "linked_hostname", "site_key")


class CommeraCloudSettings(Document):
	"""This site's link to Commera Cloud. Link fields are written by `commera.cloud.link`."""

	def before_save(self) -> None:
		if self.disabled:
			for field in LINK_FIELDS:
				self.set(field, None)

	@property
	def site_key_value(self) -> str | None:
		return self.get_password("site_key", raise_exception=False)

from frappe.model.document import Document

LINK_FIELDS = (
	"site",
	"team",
	"server_url",
	"linked_on",
	"linked_hostname",
	"linked_fc_team",
	"site_key",
)
PENDING_REVOCATION_FIELDS = ("pending_revocation_server_url", "pending_revocation_key")


class CommeraCloudSettings(Document):
	"""This site's link to Commera Cloud. Link fields are written by `commera.cloud.link`."""

	def before_save(self) -> None:
		if not self.disabled:
			return
		server_url = self.server_url
		site_key = self.site_key_value
		if server_url and site_key:
			from commera.cloud.link import revoke_site_key

			if revoke_site_key(server_url, site_key):
				for field in PENDING_REVOCATION_FIELDS:
					self.set(field, None)
			else:
				self.pending_revocation_server_url = server_url
				self.pending_revocation_key = site_key
				self.flags.queue_revocation_retry = True
		for field in LINK_FIELDS:
			self.set(field, None)

	def on_update(self) -> None:
		if self.flags.queue_revocation_retry:
			from commera.cloud.link import queue_pending_revocation

			queue_pending_revocation(after_commit=True)

	@property
	def site_key_value(self) -> str | None:
		return self.get_password("site_key", raise_exception=False)

	@property
	def pending_revocation_key_value(self) -> str | None:
		return self.get_password("pending_revocation_key", raise_exception=False)

# Copyright (c) 2026, company@bwhstudios.com and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.core.doctype.user_invitation.user_invitation import INVITATION_EXPIRY_DAYS
from frappe.model.document import Document
from frappe.utils import add_days, get_fullname, get_url, now, sha256_hash

from commera.emails.notifications import EMAIL_WRAPPER, get_brand_context
from commera.localization import Language
from commera.localization.formatter import Formatter
from commera.storefront.branding import BUNDLED_EMAIL_LOGO

JOIN_PAGE = "/commera/join"


def get_invite_brand() -> dict:
	brand = get_brand_context()
	return {**brand, "logo": brand["logo"] or get_url(BUNDLED_EMAIL_LOGO)}


class StoreUserInvitation(Document):
	def send_invitation_mail(self):
		if self.app_name != "commera":
			return super().send_invitation_mail()

		key = frappe.generate_hash()
		self.db_set("key", sha256_hash(key))
		brand = get_invite_brand()
		inviter = get_fullname(self.invited_by)
		self.send_store_mail(
			subject=_("{0} invited you to {1}").format(inviter, brand["name"]),
			template="commera_user_invite",
			brand=brand,
			inviter=inviter,
			expires_on=Formatter(Language.from_code(frappe.local.lang)).date(
				add_days(self.creation, INVITATION_EXPIRY_DAYS), "long"
			),
			invite_url=get_url(f"{JOIN_PAGE}?key={key}"),
		)
		self.db_set("email_sent_at", now())
		return key

	@frappe.whitelist(methods=["POST"])
	def cancel_invite(self):
		if self.app_name != "commera":
			return super().cancel_invite()
		return self.close_store_invite("Cancelled")

	@frappe.whitelist(methods=["POST"])
	def expire(self):
		if self.app_name != "commera":
			return super().expire()
		self.close_store_invite("Expired")

	def close_store_invite(self, status: str) -> bool:
		if self.status != "Pending":
			return False
		self.status = status
		self.save()
		brand = get_invite_brand()
		subject = (
			_("Your invite to {0} was cancelled")
			if status == "Cancelled"
			else _("Your invite to {0} expired")
		)
		self.send_store_mail(
			subject=subject.format(brand["name"]),
			template="commera_user_invite_closed",
			brand=brand,
			is_cancelled=status == "Cancelled",
		)
		return True

	def send_store_mail(self, subject: str, template: str, **args):
		frappe.sendmail(
			recipients=self.email,
			subject=subject,
			template=template,
			args={**args, "language": frappe.local.lang},
			wrapper=EMAIL_WRAPPER,
			add_css=False,
			add_unsubscribe_link=False,
			now=True,
		)

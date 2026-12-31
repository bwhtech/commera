import frappe


def get_transaction_batch(flag: str, new_batch, enqueue_batch):
	batch = frappe.local.flags.get(flag)
	if batch is None:
		batch = frappe.local.flags[flag] = new_batch()
		frappe.db.after_commit.add(enqueue_batch)
		frappe.db.after_rollback.add(lambda: frappe.local.flags.pop(flag, None))
	return batch

import hashlib

import frappe
from frappe.query_builder import CustomFunction
from frappe.query_builder.utils import ImportMapper, db_type_is
from frappe.utils import cstr
from pypika.terms import Function


def find_in_set_mariadb(value, values):
	return Function("FIND_IN_SET", Function("BINARY", value), Function("BINARY", values))


def find_in_set_sqlite(value, values):
	return Function("INSTR", Function("CONCAT", ",", values, ","), Function("CONCAT", ",", value, ","))


def sha2_sqlite(value, length):
	if not frappe.db._conn:
		frappe.db.connect()
	frappe.db._conn.create_function("SHA2", 2, hash_text, deterministic=True)
	return Function("SHA2", value, length)


def hash_text(value, length) -> str | None:
	return None if value is None else hashlib.new(f"sha{length}", cstr(value).encode()).hexdigest()


FindInSet = ImportMapper({db_type_is.MARIADB: find_in_set_mariadb, db_type_is.SQLITE: find_in_set_sqlite})
Greatest = ImportMapper(
	{
		db_type_is.MARIADB: CustomFunction("GREATEST", ["first", "second"]),
		db_type_is.POSTGRES: CustomFunction("GREATEST", ["first", "second"]),
		db_type_is.SQLITE: CustomFunction("MAX", ["first", "second"]),
	}
)
JsonArrayAgg = ImportMapper(
	{
		db_type_is.MARIADB: CustomFunction("JSON_ARRAYAGG", ["value"]),
		db_type_is.SQLITE: CustomFunction("JSON_GROUP_ARRAY", ["value"]),
	}
)
Sha2 = ImportMapper(
	{
		db_type_is.MARIADB: CustomFunction("SHA2", ["value", "length"]),
		db_type_is.SQLITE: sha2_sqlite,
	}
)

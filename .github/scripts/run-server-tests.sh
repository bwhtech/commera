#!/usr/bin/env bash
set -euo pipefail

shards="${1:-6}"
matrix_shard="${2:-1}"
matrix_total="${3:-1}"
queue_dir="$RUNNER_TEMP/mariadb-queue"
mkdir -p "$queue_dir"
modules_json="$queue_dir/modules.json"
queue_counter="$queue_dir/queue.txt"

# Ensure static app assets symlink and Arabic .mo files exist when frontend build was skipped.
mkdir -p sites/assets
ln -sfn ../../apps/commera/commera/public sites/assets/commera
if [[ ! -s sites/assets/locale/ar/LC_MESSAGES/frappe.mo ]]; then
	(
		cd sites
		../env/bin/python -c "from frappe.gettext.translate import compile_translations; compile_translations('frappe', 'ar', verbose=False); compile_translations('commera', 'ar', verbose=False)"
	)
fi

(
	cd sites
	SHARDS="$shards" MATRIX_SHARD="$matrix_shard" MATRIX_TOTAL="$matrix_total" ../env/bin/python - "$modules_json" <<'PY'
import json
import os
import sys
from pathlib import Path

import frappe

# Seed LPT ordering from real CI module timings so slowest files start immediately.
HEAVY_FIRST = (
	"commera.tests.test_payment_hooks",
	"commera.tests.test_discount_codes",
	"commera.tests.test_admin_catalog",
	"commera.tests.test_plugin_events",
	"commera.tests.test_admin_orders",
	"commera.tests.test_admin_customer_list",
	"commera.tests.test_order_status",
	"commera.tests.test_cart_checkout",
	"commera.tests.test_market_tax_checkout",
	"commera.tests.test_checkout_hooks",
	"commera.tests.test_market_taxes",
	"commera.tests.test_sdk_checkout",
	"commera.tests.test_server_cart",
	"commera.tests.test_customizations",
	"commera.builder_themes.tests.test_builder_themes",
	"commera.tests.test_product_onboarding",
	"commera.search.test_search_prices",
	"commera.tests.test_market_orders",
	"commera.tests.test_admin_theme",
	"commera.tests.test_cart_currency",
	"commera.tests.test_sdk",
	"commera.tests.test_search_languages",
	"commera.tests.test_storefront_currency",
	"commera.tests.test_currency_signs",
	"commera.tests.test_markdown_pages",
	"commera.tests.test_merchant_feed",
	"commera.tests.test_order_refunds",
	"commera.tests.test_product_listing_page_size",
	"commera.tests.test_market_cart",
	"commera.tests.test_cart_tax_rules",
	"commera.shop_themes.tests.test_theme_engine",
	"commera.tests.test_theme_section_translation",
	"commera.tests.test_formatter",
	"commera.tests.test_storefront_number_format",
	"commera.tests.test_checkout_delivery_label",
)
heavy_rank = {m: i for i, m in enumerate(HEAVY_FIRST)}

root = Path(frappe.get_app_path("commera"))
entries = []
for path_str, dirs, files in os.walk(root):
	dirs[:] = [
		d
		for d in dirs
		if not d.startswith(".") and d not in {"locals", "node_modules", "public", "__pycache__"}
	]
	if os.path.sep.join(["doctype", "doctype", "boilerplate"]) in path_str:
		continue
	path = Path(path_str)
	for name in files:
		if name.startswith("test_") and name.endswith(".py") and name != "test_runner.py":
			file_path = path / name
			module = ".".join(file_path.relative_to(root.parent).with_suffix("").parts)
			entries.append((module, file_path.stat().st_size))

entries.sort(key=lambda item: (heavy_rank.get(item[0], len(HEAVY_FIRST)), -item[1], item[0]))
matrix_shard = int(os.environ.get("MATRIX_SHARD", "1"))
matrix_total = int(os.environ.get("MATRIX_TOTAL", "1"))
if matrix_total > 1:
	# Snake-draft across matrix shards so heavy modules balance evenly.
	selected = []
	for idx, item in enumerate(entries):
		block = idx // matrix_total
		slot = idx % matrix_total
		owner = slot if block % 2 == 0 else (matrix_total - 1 - slot)
		if owner == matrix_shard - 1:
			selected.append(item)
	entries = selected
Path(sys.argv[1]).write_text(json.dumps([m for m, _ in entries]))
print(
	f"Discovered {len(entries)} test modules for matrix shard {matrix_shard}/{matrix_total} "
	f"({os.environ.get('SHARDS', '6')} local MariaDB workers)",
	flush=True,
)
PY
)

printf '0\n' > "$queue_counter"

sites=(test_site)
for ((i = 1; i < shards; i++)); do
	sites+=("test_site_${i}")
done

pids=()
for index in "${!sites[@]}"; do
	(
		cd sites
		../env/bin/python "$GITHUB_WORKSPACE/.github/scripts/mariadb_test_shard.py" \
			"$index" "${sites[index]}" \
			--app commera \
			--modules "$modules_json" \
			--queue "$queue_counter"
	) > "$RUNNER_TEMP/backend-${index}.log" 2>&1 &
	pids+=("$!")
done

status=0
for pid in "${pids[@]}"; do
	wait "$pid" || status=1
done

for ((i = 0; i < shards; i++)); do
	echo "::group::Shard ${i} (${sites[i]}) output"
	cat "$RUNNER_TEMP/backend-${i}.log"
	echo "::endgroup::"
done

echo "=== Worker Summaries ==="
grep '^\[worker-summary\]' "$RUNNER_TEMP"/backend-*.log || true
python3 - "$RUNNER_TEMP" <<'PY'
import glob, re, sys
total_tests = total_fail = total_err = total_skip = total_mods = 0
for p in sorted(glob.glob(f"{sys.argv[1]}/backend-*.log")):
	for line in open(p):
		if line.startswith("[worker-summary]"):
			m = re.search(r"modules=(\d+) tests=(\d+) failures=(\d+) errors=(\d+) skipped=(\d+)", line)
			if m:
				total_mods += int(m.group(1))
				total_tests += int(m.group(2))
				total_fail += int(m.group(3))
				total_err += int(m.group(4))
				total_skip += int(m.group(5))
print(f"TOTAL: {total_tests} tests across {total_mods} modules (failures={total_fail}, errors={total_err}, skipped={total_skip})")
PY

if [[ "$status" -ne 0 ]]; then
	echo "=== Failures / Errors ==="
	grep -n -E '^(FAIL:|ERROR:|::error::)' "$RUNNER_TEMP"/backend-*.log || true
fi

exit "$status"

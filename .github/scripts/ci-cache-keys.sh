#!/usr/bin/env bash
set -euo pipefail

mode="${1:?mode required (be or e2e)}"
os="${RUNNER_OS:-Linux}"
arch="${RUNNER_ARCH:-ARM64}"
branch="${FRAPPE_BRANCH:-develop}"
cache_mode="$mode"
[[ "$branch" == "develop" ]] || cache_mode="${mode}-${branch}"

fetch_sha() {
	local repo="$1" out="$2" ref_branch="$3" ref=""
	for _ in 1 2 3; do
		if ref="$(git ls-remote "https://github.com/${repo}.git" "refs/heads/${ref_branch}" 2>/dev/null)" && [[ -n "$ref" ]]; then
			awk '{print $1}' <<< "$ref" | cut -c1-12 > "$out"
			return 0
		fi
		sleep 2
	done
	printf 'fallback-%s\n' "$(date -u +%Y%m%d)" > "$out"
}

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

fetch_sha frappe/frappe "$tmp_dir/frappe" "$branch" &
fetch_sha frappe/erpnext "$tmp_dir/erpnext" "$branch" &
fetch_sha frappe/builder "$tmp_dir/builder" develop &
wait

frappe_sha="$(cat "$tmp_dir/frappe")"
erpnext_sha="$(cat "$tmp_dir/erpnext")"
builder_sha="$(cat "$tmp_dir/builder")"
upstream_hash="$(printf '%s-%s-%s' "$frappe_sha" "$erpnext_sha" "$builder_sha" | sha256sum | cut -c1-12)"

# Full patch version: a cached venv links to the runner's Python, which breaks across patches.
py_ver="$(python3 -c 'import platform; print(platform.python_version())')"
bench_hash="$(sha256sum pyproject.toml .github/scripts/prepare-pilot-bench.sh | sha256sum | cut -c1-12)"

site_paths=(
	'commera/**/doctype/**'
	'commera/**/workspace/**'
	'commera/**/customizations.py'
	'commera/fixtures/**'
	'commera/patches.txt'
	'commera/patches/**'
	'commera/hooks.py'
	'commera/modules.txt'
	'commera/install*.py'
	'commera/migrate.py'
	'commera/roles.py'
	'commera/shop_themes/**'
	'commera/themes/**'
	'.github/scripts/setup-mariadb-sites.sh'
	'.github/scripts/ci-cache-keys.sh'
)
if [[ "$mode" == "e2e" ]]; then
	site_paths+=(
		'commera/tests/e2e_support.py'
		'commera/public/images/**'
	)
fi
site_hash="$(git ls-files -s -- "${site_paths[@]}" | sha256sum | cut -c1-12)"

{
	echo "frappe_sha=${frappe_sha}"
	echo "bench_prefix=commera-bench-v1-${cache_mode}-${os}-${arch}-py${py_ver}-"
	echo "bench_key=commera-bench-v1-${cache_mode}-${os}-${arch}-py${py_ver}-${upstream_hash}-${bench_hash}"
	echo "site_prefix=commera-site-v1-${cache_mode}-${os}-${arch}-py${py_ver}-"
	echo "site_key=commera-site-v1-${cache_mode}-${os}-${arch}-py${py_ver}-${upstream_hash}-${site_hash}"
} >> "$GITHUB_OUTPUT"

if [[ "$mode" == "e2e" ]]; then
	assets_hash="$(git ls-files -s -- \
		package.json \
		yarn.lock \
		dashboard \
		commera/builder_plugin \
		core_plugins \
		commera/public/css/main.css \
		commera/public/css/font.css \
		commera/public/js \
		packages/storefront \
		commera/templates \
		commera/themes \
		commera/www \
		.github/scripts/e2e-ensure-assets.sh \
		.github/scripts/ci-cache-keys.sh \
		| sha256sum | cut -c1-12)"
	echo "assets_key=commera-assets-v1-${os}-${arch}-${assets_hash}" >> "$GITHUB_OUTPUT"
fi

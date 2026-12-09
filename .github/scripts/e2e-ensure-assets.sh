#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/pilot/bin:$HOME/.local/bin:$PATH"
bench_dir="$HOME/pilot/benches/frappe-bench"
app_dir="$bench_dir/apps/commera"
cache_dir="$HOME/.cache/commera-assets"

cd "$bench_dir"

cache_complete() {
	[[ -s "$cache_dir/www/commera.html" ]] \
		&& [[ -d "$cache_dir/public/commera" ]] \
		&& [[ -d "$cache_dir/public/dist" ]] \
		&& [[ -s "$cache_dir/public/css/tailwind.css" ]] \
		&& [[ -s "$cache_dir/commera-assets.json" ]]
}

if [[ "${ASSETS_HIT:-}" == "true" ]] && cache_complete; then
	echo "::notice::Commera E2E assets cache HIT — restoring built assets"
	mkdir -p "$app_dir/commera/www" "$app_dir/commera/public/css" "$bench_dir/sites/assets"
	cp -a "$cache_dir/www/commera.html" "$app_dir/commera/www/commera.html"
	rm -rf "$app_dir/commera/public/commera" "$app_dir/commera/public/dist" "$app_dir/commera/public/builder_plugins" "$app_dir/commera/public/plugin-host"
	cp -a "$cache_dir/public/commera" "$app_dir/commera/public/commera"
	cp -a "$cache_dir/public/dist" "$app_dir/commera/public/dist"
	[[ -d "$cache_dir/public/builder_plugins" ]] && cp -a "$cache_dir/public/builder_plugins" "$app_dir/commera/public/builder_plugins"
	[[ -d "$cache_dir/public/plugin-host" ]] && cp -a "$cache_dir/public/plugin-host" "$app_dir/commera/public/plugin-host"
	cp -a "$cache_dir/public/css/tailwind.css" "$app_dir/commera/public/css/tailwind.css"
	if [[ -s "$bench_dir/sites/assets/assets.json" ]]; then
		jq -s '.[0] * .[1]' "$bench_dir/sites/assets/assets.json" "$cache_dir/commera-assets.json" > "$RUNNER_TEMP/assets.json"
		mv "$RUNNER_TEMP/assets.json" "$bench_dir/sites/assets/assets.json"
	else
		cp -a "$cache_dir/commera-assets.json" "$bench_dir/sites/assets/assets.json"
	fi
else
	echo "::notice::Commera E2E assets cache MISS — building commera frontend assets"
	export PUPPETEER_SKIP_DOWNLOAD=true
	(
		cd "$app_dir"
		yarn install --frozen-lockfile --non-interactive
	)
	CI=Yes pilot build --apps commera
	rm -rf "$cache_dir"
	mkdir -p "$cache_dir/www" "$cache_dir/public/css"
	cp -a "$app_dir/commera/www/commera.html" "$cache_dir/www/commera.html"
	cp -a "$app_dir/commera/public/commera" "$cache_dir/public/commera"
	cp -a "$app_dir/commera/public/dist" "$cache_dir/public/dist"
	[[ -d "$app_dir/commera/public/builder_plugins" ]] && cp -a "$app_dir/commera/public/builder_plugins" "$cache_dir/public/builder_plugins"
	[[ -d "$app_dir/commera/public/plugin-host" ]] && cp -a "$app_dir/commera/public/plugin-host" "$cache_dir/public/plugin-host"
	cp -a "$app_dir/commera/public/css/tailwind.css" "$cache_dir/public/css/tailwind.css"
	jq 'with_entries(select(.value | strings | contains("/assets/commera/")))' "$bench_dir/sites/assets/assets.json" > "$cache_dir/commera-assets.json"
fi

mkdir -p "$bench_dir/sites/assets"
ln -sfn ../../apps/commera/commera/public "$bench_dir/sites/assets/commera"
ln -sfn ../../apps/erpnext/erpnext/public "$bench_dir/sites/assets/erpnext"
ln -sfn ../../apps/builder/builder/public "$bench_dir/sites/assets/builder"

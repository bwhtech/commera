#!/usr/bin/env bash
set -euo pipefail

mode="${1:?mode required (be or e2e)}"
export PATH="$HOME/pilot/bin:$HOME/.local/bin:$PATH"
printf '%s\n' "$HOME/pilot/bin" "$HOME/.local/bin" >> "$GITHUB_PATH"
bench_dir="$HOME/pilot/benches/frappe-bench"

update_repo() {
	local dir="$1" remote="$2" ref="$3"
	git -C "$dir" fetch --no-tags --depth 1 "$remote" "$ref" >/dev/null 2>&1
	git -C "$dir" checkout -f FETCH_HEAD >/dev/null 2>&1
}

if [[ "${BENCH_HIT:-}" == "true" && -x "$bench_dir/env/bin/python" && -d "$bench_dir/apps/commera" ]]; then
	echo "::notice::Pilot bench exact cache HIT (${mode}) — updating commera in place"
	cd "$bench_dir"
	update_repo apps/commera "$GITHUB_WORKSPACE" HEAD
	git -C apps/commera clean -fdx >/dev/null
elif [[ -x "$bench_dir/env/bin/python" && -d "$bench_dir/apps/commera" && -d "$bench_dir/apps/frappe" ]]; then
	echo "::notice::Pilot bench prefix cache HIT (${mode}) — fast-updating apps in place"
	cd "$bench_dir"
	old_pyproj="$(sha256sum apps/commera/pyproject.toml 2>/dev/null | awk '{print $1}' || true)"
	update_repo apps/frappe origin develop &
	p1=$!
	update_repo apps/erpnext origin develop &
	p2=$!
	update_repo apps/builder origin develop &
	p3=$!
	update_repo apps/commera "$GITHUB_WORKSPACE" HEAD &
	p4=$!
	wait "$p1" "$p2" "$p3" "$p4"
	git -C apps/commera clean -fdx >/dev/null
	new_pyproj="$(sha256sum apps/commera/pyproject.toml | awk '{print $1}')"
	if [[ "$old_pyproj" != "$new_pyproj" ]]; then
		# uv comes from Pilot's installer, which the cached bench skips
		command -v uv >/dev/null || python -m pip install --quiet uv
		uv pip install --quiet --python env/bin/python -e apps/commera
	fi
else
	echo "::notice::Pilot bench cache MISS (${mode}) — initializing Pilot bench"
	# A restored cache that failed the checks above still holds ~/pilot/.admin-venv, which stops the installer.
	[[ "${GITHUB_ACTIONS:-}" == "true" ]] && rm -rf "$HOME/pilot"
	echo 'man-db man-db/auto-update boolean false' | sudo debconf-set-selections
	curl -fsSL https://raw.githubusercontent.com/frappe/pilot/develop/install.sh | sh -s -- --ci
	pilot new frappe-bench --frappe-branch develop --database mariadb
	pilot -b frappe-bench set-bench-config admin_allow_site_to_pilot_communication false
	pilot -b frappe-bench set-bench-config mariadb_existing true
	pilot -b frappe-bench set-bench-config mariadb_host 127.0.0.1
	pilot -b frappe-bench set-bench-config mariadb_port 3306
	pilot -b frappe-bench set-bench-config mariadb_admin_user root
	pilot -b frappe-bench set-bench-config mariadb_password root
	pilot -b frappe-bench set-bench-config watch_apps_js false
	pilot -b frappe-bench set-bench-config reload_python false

	if [[ "$mode" == "be" ]]; then
		pilot -b frappe-bench init --skip-frontend
	else
		pilot -b frappe-bench init
	fi

	cd "$bench_dir"
	git -C "$GITHUB_WORKSPACE" branch -f ci-head HEAD
	CI=Yes pilot get-app https://github.com/frappe/erpnext.git --branch develop --skip-assets
	CI=Yes pilot get-app "$GITHUB_WORKSPACE" --branch ci-head --skip-assets
	# Builder develop reports 1.0.0-dev, below commera's builder floor, so Pilot refuses it: install
	# master, then move to develop as the cached path above does.
	CI=Yes pilot get-app https://github.com/frappe/builder.git --branch master --skip-assets
	update_repo apps/builder origin develop

	if [[ "$mode" == "be" ]]; then
		uv pip install --quiet --python env/bin/python -e "apps/frappe[test]"
	fi
fi

cd "$bench_dir"

# Keep common_site_config free of db_socket so `pilot new-site` connects via 127.0.0.1;
# setup-mariadb-sites.sh adds db_socket per site after provisioning.
if [[ "$mode" == "be" ]]; then
	jq 'del(.db_socket) + {redis_cache: "unix:///tmp/redis_cache.sock", redis_queue: "unix:///tmp/redis_queue.sock"}' \
		sites/common_site_config.json > "$RUNNER_TEMP/csc.json"
	mv "$RUNNER_TEMP/csc.json" sites/common_site_config.json
	for service in cache queue; do
		sock="/tmp/redis_${service}.sock"
		if ! redis-cli -s "$sock" ping 2>/dev/null | grep -qx PONG; then
			rm -f "$sock"
			setsid redis-server "config/redis_${service}.conf" --unixsocket "$sock" --unixsocketperm 777 </dev/null > "$RUNNER_TEMP/redis-${service}.log" 2>&1 &
			timeout 15 bash -c 'until redis-cli -s "$1" ping 2>/dev/null | grep -qx PONG; do sleep 0.1; done' _ "$sock"
		fi
	done
else
	jq 'del(.db_socket) + {webserver_port: 8010}' sites/common_site_config.json > "$RUNNER_TEMP/csc.json"
	mv "$RUNNER_TEMP/csc.json" sites/common_site_config.json
	for service in cache queue; do
		url="$(jq -r ".redis_${service}" sites/common_site_config.json)"
		if ! redis-cli -u "$url" ping 2>/dev/null | grep -qx PONG; then
			setsid redis-server "config/redis_${service}.conf" </dev/null > "$RUNNER_TEMP/redis-${service}.log" 2>&1 &
			timeout 15 bash -c 'until redis-cli -u "$1" ping 2>/dev/null | grep -qx PONG; do sleep 0.1; done' _ "$url"
		fi
	done
fi

rm -rf "$bench_dir/logs"/* "$bench_dir/sites/test_site"* "$bench_dir/sites/fresh_site"

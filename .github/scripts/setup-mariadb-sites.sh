#!/usr/bin/env bash
set -euo pipefail

# Provision and clone MariaDB sites from a cached SQL dump (with incremental migrate on prefix hits).
# Usage: setup-mariadb-sites.sh <be|e2e> [shard_count]
mode="${1:?mode required (be or e2e)}"
shards="${2:-6}"

export PATH="$HOME/pilot/bin:$HOME/.local/bin:$PATH"
bench_dir="$HOME/pilot/benches/frappe-bench"
cache_dir="$HOME/.cache/commera-site-${mode}"
cd "$bench_dir"

export MYSQL_PWD=root
client=(--socket=/run/mysqld/mysqld.sock --user=root)

restore_site_from_dump() {
	local site="$1" db="$2" pass="$3" template_dir="$4" dump_file="$5"
	mariadb "${client[@]}" <<SQL
DROP DATABASE IF EXISTS \`$db\`;
CREATE DATABASE \`$db\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '$db'@'localhost' IDENTIFIED BY '$pass';
ALTER USER '$db'@'localhost' IDENTIFIED BY '$pass';
GRANT ALL ON \`$db\`.* TO '$db'@'localhost';
CREATE USER IF NOT EXISTS '$db'@'%' IDENTIFIED BY '$pass';
ALTER USER '$db'@'%' IDENTIFIED BY '$pass';
GRANT ALL ON \`$db\`.* TO '$db'@'%';
SQL
	mariadb "${client[@]}" "$db" < "$dump_file"
	rm -rf "sites/$site"
	cp -a "$template_dir" "sites/$site"
	jq --arg db "$db" --arg pass "$pass" \
		'. + {db_name: $db, db_user: $db, db_password: $pass, db_socket: "/run/mysqld/mysqld.sock", throttle_user_limit: 5000}' \
		"$template_dir/site_config.json" > "sites/$site/site_config.json"
}

create_base_site() {
	local site="$1" db_name db_user db_pass
	pilot new-site "$site" --admin-password admin --apps frappe erpnext builder commera --skip-assets
	db_name="$(jq -er .db_name "sites/$site/site_config.json")"
	db_user="$(jq -er '.db_user // .db_name' "sites/$site/site_config.json")"
	db_pass="$(jq -er .db_password "sites/$site/site_config.json")"
	mariadb "${client[@]}" <<SQL
CREATE USER IF NOT EXISTS '$db_user'@'localhost' IDENTIFIED BY '$db_pass';
ALTER USER '$db_user'@'localhost' IDENTIFIED BY '$db_pass';
GRANT ALL ON \`$db_name\`.* TO '$db_user'@'localhost';
FLUSH PRIVILEGES;
SQL
	# The tests make more users than the 60 per hour that Frappe allows.
	jq '. + {allow_tests: true, throttle_user_limit: 5000, db_socket: "/run/mysqld/mysqld.sock"}' "sites/$site/site_config.json" > "$RUNNER_TEMP/${site}_config.json"
	mv "$RUNNER_TEMP/${site}_config.json" "sites/$site/site_config.json"
	# Shop Theme records sync on migrate, not on install-app.
	pilot frappe --site "$site" migrate
}

if [[ "$mode" == "be" ]]; then
	snapshot="$RUNNER_TEMP/commera-be-site.sql"
	trap 'rm -f "$snapshot"' EXIT

	if [[ "${SITE_HIT:-}" == "true" && -f "$cache_dir/dump.sql" && -d "$cache_dir/site" ]]; then
		echo "::notice::Backend site snapshot exact HIT — cloning ${shards} sites from cached dump"
		cp "$cache_dir/dump.sql" "$snapshot"
		restore_template=1
	elif [[ -f "$cache_dir/dump.sql" && -d "$cache_dir/site" ]]; then
		echo "::notice::Backend site snapshot prefix HIT — restoring and running incremental migrate"
		t_db="$(jq -er .db_name "$cache_dir/site/site_config.json")"
		t_pass="$(jq -er .db_password "$cache_dir/site/site_config.json")"
		restore_site_from_dump test_site "$t_db" "$t_pass" "$cache_dir/site" "$cache_dir/dump.sql"
		mariadb "${client[@]}" -e "FLUSH PRIVILEGES;"
		pilot frappe --site test_site migrate
		pilot frappe --site test_site execute commera.install.before_tests
		mariadb-dump "${client[@]}" --single-transaction --hex-blob "$t_db" > "$snapshot"
		rm -rf "$cache_dir"
		mkdir -p "$cache_dir"
		cp "$snapshot" "$cache_dir/dump.sql"
		cp -a sites/test_site "$cache_dir/site"
		restore_template=0
	else
		echo "::notice::Backend site snapshot MISS — creating and seeding test_site"
		create_base_site test_site
		pilot frappe --site test_site execute commera.install.before_tests
		db_name="$(jq -er .db_name sites/test_site/site_config.json)"
		mariadb-dump "${client[@]}" --single-transaction --hex-blob "$db_name" > "$snapshot"
		rm -rf "$cache_dir"
		mkdir -p "$cache_dir"
		cp "$snapshot" "$cache_dir/dump.sql"
		cp -a sites/test_site "$cache_dir/site"
		restore_template=0
	fi

	pids=()
	if [[ "$restore_template" == "1" ]]; then
		t_db="$(jq -er .db_name "$cache_dir/site/site_config.json")"
		t_pass="$(jq -er .db_password "$cache_dir/site/site_config.json")"
		(restore_site_from_dump test_site "$t_db" "$t_pass" "$cache_dir/site" "$snapshot") &
		pids+=("$!")
	fi

	for ((i = 1; i < shards; i++)); do
		(restore_site_from_dump "test_site_${i}" "commeratest${i}" "commera-ci" "$cache_dir/site" "$snapshot") &
		pids+=("$!")
	done

	status=0
	for pid in "${pids[@]}"; do
		wait "$pid" || status=1
	done
	mariadb "${client[@]}" -e "FLUSH PRIVILEGES;"
	exit "$status"
fi

# E2E mode: fresh_site (never ran setup) + N seeded sites (test_site, test_site_2..N)
seed_hash="$(git -C "$GITHUB_WORKSPACE" ls-files -s -- commera/tests/e2e_support.py commera/install*.py | sha256sum | cut -c1-12)"

if [[ "${SITE_HIT:-}" == "true" && -f "$cache_dir/fresh.sql" && -f "$cache_dir/seeded.sql" && -d "$cache_dir/fresh_site" && -d "$cache_dir/seeded_site" ]]; then
	echo "::notice::E2E site snapshot exact HIT — restoring fresh_site and ${shards} seeded sites in parallel"
	pids=()
	(restore_site_from_dump fresh_site commerafresh "commera-ci" "$cache_dir/fresh_site" "$cache_dir/fresh.sql") &
	pids+=("$!")
	(restore_site_from_dump test_site commeraseed1 "commera-ci" "$cache_dir/seeded_site" "$cache_dir/seeded.sql") &
	pids+=("$!")
	for ((i = 2; i <= shards; i++)); do
		(restore_site_from_dump "test_site_${i}" "commeraseed${i}" "commera-ci" "$cache_dir/seeded_site" "$cache_dir/seeded.sql") &
		pids+=("$!")
	done
	status=0
	for pid in "${pids[@]}"; do
		wait "$pid" || status=1
	done
	mariadb "${client[@]}" -e "FLUSH PRIVILEGES;"
	exit "$status"
fi

if [[ -f "$cache_dir/fresh.sql" && -f "$cache_dir/seeded.sql" && -d "$cache_dir/fresh_site" && -d "$cache_dir/seeded_site" && "$(cat "$cache_dir/seed_hash" 2>/dev/null || true)" == "$seed_hash" ]]; then
	echo "::notice::E2E site snapshot prefix HIT — running incremental migrate on fresh_site and test_site"
	(restore_site_from_dump fresh_site commerafresh "commera-ci" "$cache_dir/fresh_site" "$cache_dir/fresh.sql") &
	p1=$!
	(restore_site_from_dump test_site commeraseed1 "commera-ci" "$cache_dir/seeded_site" "$cache_dir/seeded.sql") &
	p2=$!
	wait "$p1" "$p2"
	mariadb "${client[@]}" -e "FLUSH PRIVILEGES;"
	pilot frappe --site fresh_site migrate &
	m1=$!
	pilot frappe --site test_site migrate &
	m2=$!
	wait "$m1" "$m2"

	rm -rf "$cache_dir"
	mkdir -p "$cache_dir"
	echo "$seed_hash" > "$cache_dir/seed_hash"
	mariadb-dump "${client[@]}" --single-transaction --hex-blob commerafresh > "$cache_dir/fresh.sql" &
	d1=$!
	mariadb-dump "${client[@]}" --single-transaction --hex-blob commeraseed1 > "$cache_dir/seeded.sql" &
	d2=$!
	cp -a sites/fresh_site "$cache_dir/fresh_site" &
	d3=$!
	cp -a sites/test_site "$cache_dir/seeded_site" &
	d4=$!
	wait "$d1" "$d2" "$d3" "$d4"

	pids=()
	for ((i = 2; i <= shards; i++)); do
		(restore_site_from_dump "test_site_${i}" "commeraseed${i}" "commera-ci" "$cache_dir/seeded_site" "$cache_dir/seeded.sql") &
		pids+=("$!")
	done
	status=0
	for pid in "${pids[@]}"; do
		wait "$pid" || status=1
	done
	mariadb "${client[@]}" -e "FLUSH PRIVILEGES;"
	exit "$status"
fi

echo "::notice::E2E site snapshot MISS — creating fresh_site and seeding test_site"
create_base_site test_site

rm -rf "$cache_dir"
mkdir -p "$cache_dir"
echo "$seed_hash" > "$cache_dir/seed_hash"
db_name="$(jq -er .db_name sites/test_site/site_config.json)"
mariadb-dump "${client[@]}" --single-transaction --hex-blob "$db_name" > "$cache_dir/fresh.sql"
cp -a sites/test_site "$cache_dir/fresh_site"

(restore_site_from_dump fresh_site commerafresh "commera-ci" "$cache_dir/fresh_site" "$cache_dir/fresh.sql") &
fresh_pid="$!"

pilot frappe --site test_site execute commera.tests.e2e_support.seed | tee "$RUNNER_TEMP/seed.log"
grep -q E2E_SEED_OK "$RUNNER_TEMP/seed.log"

mariadb-dump "${client[@]}" --single-transaction --hex-blob "$db_name" > "$cache_dir/seeded.sql"
cp -a sites/test_site "$cache_dir/seeded_site"

pids=("$fresh_pid")
for ((i = 2; i <= shards; i++)); do
	(restore_site_from_dump "test_site_${i}" "commeraseed${i}" "commera-ci" "$cache_dir/seeded_site" "$cache_dir/seeded.sql") &
	pids+=("$!")
done

status=0
for pid in "${pids[@]}"; do
	wait "$pid" || status=1
done
mariadb "${client[@]}" -e "FLUSH PRIVILEGES;"
exit "$status"

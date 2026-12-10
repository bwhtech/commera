#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/sbin:/sbin:$PATH"

# Install and start native MariaDB 11.8 on /dev/shm (RAM tmpfs) with Unix socket and CI tuning.
# Uses mariadb-server-core (no galera/systemd postinst) to avoid container + docker-proxy overhead.
need_mariadb=0
if ! command -v mariadbd >/dev/null || ! mariadbd --version | grep -q '11\.8\.'; then
	need_mariadb=1
fi

missing_pkgs=()
if [[ "$need_mariadb" == "1" ]]; then
	missing_pkgs+=(mariadb-server-core mariadb-client mariadb-client-compat libmariadb3)
else
	command -v mariadb-dump >/dev/null || missing_pkgs+=(mariadb-client mariadb-client-compat)
	ldconfig -p | grep -q libmariadb.so.3 || missing_pkgs+=(libmariadb3)
fi
command -v redis-server >/dev/null || missing_pkgs+=(redis-server)

if [[ "${#missing_pkgs[@]}" -gt 0 ]]; then
	if [[ "$need_mariadb" == "1" ]]; then
		# shellcheck disable=SC1091
		suite="$(. /etc/os-release && echo "${VERSION_CODENAME:-noble}")"
		sudo mkdir -p /etc/apt/keyrings
		curl -fsSL --retry 3 https://mariadb.org/mariadb_release_signing_key.pgp \
			| sudo tee /etc/apt/keyrings/mariadb-keyring.pgp >/dev/null
		sudo tee /etc/apt/sources.list.d/mariadb.sources >/dev/null <<EOF
Types: deb
URIs: https://deb.mariadb.org/11.8/ubuntu
Suites: ${suite}
Components: main
Signed-By: /etc/apt/keyrings/mariadb-keyring.pgp
EOF
	fi
	echo 'man-db man-db/auto-update boolean false' | sudo debconf-set-selections
	printf '#!/bin/sh\nexit 101\n' | sudo tee /usr/sbin/policy-rc.d >/dev/null
	sudo chmod +x /usr/sbin/policy-rc.d
	sudo apt-get -o Acquire::Retries=3 update -qq
	sudo DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get -o Acquire::Retries=3 install -y -qq --no-install-recommends "${missing_pkgs[@]}"
	sudo rm -f /usr/sbin/policy-rc.d
fi

sudo systemctl stop mariadb mysql 2>/dev/null || true
sudo pkill -x mariadbd mysqld 2>/dev/null || true

db_user="$(id -un)"
sudo rm -rf /dev/shm/mysql /run/mysqld
sudo mkdir -p /dev/shm/mysql /run/mysqld
sudo chown -R "${db_user}:${db_user}" /dev/shm/mysql /run/mysqld
sudo chmod 755 /run/mysqld

mariadb-install-db --user="$db_user" --datadir=/dev/shm/mysql --auth-root-authentication-method=normal >/dev/null 2>&1

setsid mariadbd \
	--user="$db_user" \
	--datadir=/dev/shm/mysql \
	--socket=/run/mysqld/mysqld.sock \
	--pid-file=/run/mysqld/mysqld.pid \
	--port=3306 \
	--bind-address=127.0.0.1 \
	--skip-name-resolve \
	--skip-log-bin \
	--performance-schema=OFF \
	--innodb-doublewrite=0 \
	--innodb-flush-log-at-trx-commit=0 \
	--sync-binlog=0 \
	--innodb-buffer-pool-size=1G \
	--innodb-adaptive-hash-index=OFF \
	--innodb-stats-on-metadata=OFF \
	--table-open-cache=4000 \
	--max-connections=200 \
	--character-set-server=utf8mb4 \
	--collation-server=utf8mb4_unicode_ci \
	</dev/null > "$RUNNER_TEMP/mariadbd.log" 2>&1 &

ready=0
for _ in $(seq 1 60); do
	if mariadb --socket=/run/mysqld/mysqld.sock -u root -e "SELECT 1" >/dev/null 2>&1; then
		ready=1
		break
	fi
	sleep 0.25
done
if [[ "$ready" != "1" ]]; then
	echo "Native mariadbd failed to start" >&2
	cat "$RUNNER_TEMP/mariadbd.log" || true
	exit 1
fi

mariadb --socket=/run/mysqld/mysqld.sock -u root <<'SQL'
ALTER USER 'root'@'localhost' IDENTIFIED VIA mysql_native_password USING PASSWORD('root');
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY 'root';
ALTER USER 'root'@'127.0.0.1' IDENTIFIED BY 'root';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;
CREATE USER IF NOT EXISTS 'root'@'%' IDENTIFIED BY 'root';
ALTER USER 'root'@'%' IDENTIFIED BY 'root';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'%' WITH GRANT OPTION;
FLUSH PRIVILEGES;
SQL

printf '[client]\nskip-ssl\n' > "$HOME/.my.cnf"
mariadb --socket=/run/mysqld/mysqld.sock -u root -proot -e "SELECT VERSION();"

#!/bin/bash
set -e

# Local hrms source (this repo), mounted by docker-compose.yml
HRMS_SRC=/home/frappe/hrms-src

if [ -d "/home/frappe/frappe-bench/apps/frappe" ]; then
    echo "Bench already exists, skipping init"
    cd frappe-bench
    exec bench start
fi

echo "Creating new bench..."

export PATH="${NVM_DIR}/versions/node/v${NODE_VERSION_DEVELOP}/bin/:${PATH}"

bench init --skip-redis-config-generation frappe-bench

cd frappe-bench

# Use containers instead of localhost
bench set-mariadb-host mariadb
bench set-config -g db_port 3310
bench set-redis-cache-host redis://redis:6379
bench set-redis-queue-host redis://redis:6379
bench set-redis-socketio-host redis://redis:6379

# Remove redis, watch from Procfile
sed -i '/redis/d' ./Procfile
sed -i '/watch/d' ./Procfile

# Bind web server to all interfaces so it's reachable via published container port
sed -i 's/^web:.*bench serve.*/web: bench serve --port 8000 --host 0.0.0.0/' ./Procfile

# The mariadb client in frappe/bench requires SSL by default; the mariadb:10.8 container has none
printf "[client]\nskip-ssl\n" > ~/.my.cnf

bench get-app erpnext

# Use the local hrms checkout instead of cloning it from GitHub
ln -s "$HRMS_SRC" apps/hrms
bench pip install -e apps/hrms
if ! grep -qx hrms sites/apps.txt; then
    # apps.txt may lack a trailing newline; add one before appending
    [ -n "$(tail -c1 sites/apps.txt)" ] && echo >> sites/apps.txt
    echo hrms >> sites/apps.txt
fi
bench setup requirements --node
bench build

bench new-site hrms.localhost \
--force \
--mariadb-root-password 123 \
--admin-password admin \
--no-mariadb-socket

bench --site hrms.localhost install-app hrms
bench --site hrms.localhost set-config developer_mode 1
bench --site hrms.localhost enable-scheduler
bench --site hrms.localhost clear-cache
bench use hrms.localhost

exec bench start

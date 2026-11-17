#!/bin/sh
# RUN_BOOTSTRAP=1 : wait for the database, migrate, seed an EMPTY database, create the admin login. Then start the command.
set -e
if [ "${RUN_BOOTSTRAP:-0}" = "1" ]; then
  python -m scripts.bootstrap
fi
exec "$@"

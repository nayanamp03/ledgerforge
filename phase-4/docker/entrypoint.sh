#!/bin/sh

set -e
if [ "${RUN_BOOTSTRAP:-0}" = "1" ]; then
  python -m scripts.bootstrap
fi
exec "$@"

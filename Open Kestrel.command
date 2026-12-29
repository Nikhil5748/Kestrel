#!/bin/bash
# Double-click this file in Finder to open the Kestrel dashboard.
cd "$(dirname "$0")" || exit 1
exec python3 app.py "$@"

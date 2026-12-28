#!/bin/sh
set -eu
project="$(cd "$(dirname "$0")" && pwd)"
export PATH="$HOME/.local/blood:$PATH"
python3 "$project/../../blood_anything.py" transfuse "$project"
python3 "$project/../../blood_anything.py" bridge "$project"
cc "$project/host.c" -I "$project/.blood-anything" "$project/.blood-anything/libbridge.so" \
    -Wl,-rpath,"$project/.blood-anything" -o "$project/host"
"$project/host"

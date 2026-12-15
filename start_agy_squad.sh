#!/usr/bin/env bash
# start_agy_squad.sh - Launches AJANS in API-keyless Antigravity (agy) Mode!
# Leo runs continuously on high-quota 'gemini-3.8-flash-high' and commands Brock, Faye & Quinn.
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/setup_and_run.sh" --agy "$@"

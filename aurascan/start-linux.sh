#!/usr/bin/env bash
# Start AuraScan on Linux / Raspberry Pi with phone-camera support (HTTPS on port 8443)
cd "$(dirname "$0")"
chmod +x run.sh 2>/dev/null
exec ./run.sh --https "$@"

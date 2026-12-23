#!/bin/sh
# version.sh 0.1.0   before a release: the app, the Compose file and the changelog must all name this version
cd "$(dirname "$0")/../.." || exit 1
result=0
check() { grep -qF "$2" "$1" || { echo "$1 does not have: $2"; result=1; }; }
check ledger/pyproject.toml "version = \"$1\""
check ledger/compose.yaml "ghcr.io/purrmonster/tabbytally:$1}"
check CHANGELOG.md "## [$1] - "
exit $result

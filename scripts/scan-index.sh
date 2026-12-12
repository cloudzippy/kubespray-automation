#!/usr/bin/env bash
# Scan the exact Git index in a private temporary directory. No unstaged files.
set -euo pipefail
umask 077
snapshot=$(mktemp -d)
trap 'rm -rf -- "$snapshot"' EXIT
git checkout-index --all --prefix="$snapshot/"
gitleaks dir --no-banner --redact "$snapshot"

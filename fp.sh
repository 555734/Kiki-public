#!/usr/bin/env bash
# Prints only certificate fingerprints of keystores held in secrets. Never prints secrets.
set -u
for k in $(env | grep -oE '^KS_[A-Z0-9_]+' | sort -u); do
  val="${!k}"; [ -n "$val" ] || { echo "$k: (empty)"; continue; }
  f="$RUNNER_TEMP/$k.ks"; printf '%s' "$val" | base64 --decode > "$f" 2>/dev/null || { echo "$k: not base64"; continue; }
  done_one=0
  for p in $(env | grep -oE '^PW_[A-Z0-9_]+' | sort -u) NONE; do
    if [ "$p" = NONE ]; then out=$(keytool -list -v -keystore "$f" </dev/null 2>/dev/null); else pw="${!p}"; [ -n "$pw" ] || continue; out=$(keytool -list -v -keystore "$f" -storepass "$pw" 2>/dev/null); fi
    lines=$(printf '%s\n' "$out" | grep -E '^\s*(SHA1|SHA256):' )
    if [ -n "$lines" ]; then echo "$k:"; printf '%s\n' "$lines"; done_one=1; break; fi
  done
  [ $done_one = 1 ] || echo "$k: could not read certificate"
  rm -f "$f"
done

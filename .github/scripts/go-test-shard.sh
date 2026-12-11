#!/usr/bin/env bash
# Prints the Go packages that belong to one CI test shard, space separated.
#
# Usage:
#   go-test-shard.sh '<shard map>' <shard>   # print the packages of <shard>
#   go-test-shard.sh '<shard map>' --check   # verify the map partitions every package
#
# The shard map has one "name=regex" entry per line. Packages are offered to the
# regexes in order and join the first shard that matches. The single entry with an
# empty regex is the catch-all: it takes every package no regex claimed, so a new
# package is never dropped from CI.
set -euo pipefail

map="$1"
mode="${2:-}"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
packages="$(cd "$root/backend-go" && go list ./...)"

trim() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  printf '%s' "${s%"${s##*[![:space:]]}"}"
}

names=()
regexes=()
while IFS= read -r entry; do
  entry="$(trim "$entry")"
  [ -n "$entry" ] || continue
  names+=("${entry%%=*}")
  regexes+=("${entry#*=}")
done <<< "$map"

# Exactly one entry may have an empty regex: it is the catch-all shard.
catch_all=""
for i in "${!names[@]}"; do
  if [ -z "${regexes[$i]}" ]; then
    [ -z "$catch_all" ] || { echo "shard map has more than one catch-all" >&2; exit 2; }
    catch_all="${names[$i]}"
  fi
done

# owner <package>: prints the shard that runs the package.
owner() {
  local pkg="$1" i
  for i in "${!regexes[@]}"; do
    [ -n "${regexes[$i]}" ] || continue
    if [[ "$pkg" =~ ${regexes[$i]} ]]; then echo "${names[$i]}"; return; fi
  done
  if [ -n "$catch_all" ]; then
    echo "$catch_all"
  else
    echo "no shard claims $pkg; add a regex or a catch-all entry" >&2
    exit 2
  fi
}

if [ "$mode" = "--check" ]; then
  total=0
  while read -r pkg; do
    owner "$pkg" >/dev/null
    total=$((total + 1))
  done <<< "$packages"
  for i in "${!names[@]}"; do
    count="$(while read -r p; do owner "$p"; done <<< "$packages" | grep -cx "${names[$i]}" || true)"
    echo "${names[$i]}: $count"
  done
  echo "packages=$total shards=${#names[@]}"
  [ "$total" -gt 0 ] && [ "${#names[@]}" -gt 1 ]
  exit $?
fi

[ -n "$mode" ] || { echo "usage: $0 '<shard map>' <shard>|--check" >&2; exit 64; }
known=0
for i in "${!names[@]}"; do [ "${names[$i]}" = "$mode" ] && known=1; done
[ "$known" = 1 ] || { echo "unknown shard '$mode'" >&2; exit 2; }

selected="$(while read -r pkg; do
  if [ "$(owner "$pkg")" = "$mode" ]; then echo "$pkg"; fi
done <<< "$packages")"
[ -n "$selected" ] || { echo "shard '$mode' selects no package; remove it from the matrix" >&2; exit 1; }
# One line, space separated: the caller writes the result into $GITHUB_OUTPUT.
echo "${selected//$'\n'/ }"

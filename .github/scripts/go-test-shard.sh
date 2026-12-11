#!/usr/bin/env bash
# Prints what one CI shard of the Go test suite must run, on a single line.
#
# Usage:
#   go-test-shard.sh '<shard map>' <shard>    # `go test` arguments: packages, or `-run <regex>` + packages
#   go-test-shard.sh '<shard map>' --check    # validate the map against the packages of the module
#
# The shard map has one entry per line:
#   name=regex          every package matching regex joins this shard
#   name=regex:k/n      split the tests of the matching packages into n parts by
#                       sorted test name and run part k (a heavy package on several runners)
#   name=               the catch-all: takes every package no regex claimed
#
# Packages are offered to the regexes in map order. A regex must not contain ":",
# which starts the part specification. All k of an n-part split must be present,
# otherwise tests would silently never run; --check rejects such a map.
#
# Listing tests compiles the test binary; set GO_TEST_LIST_FLAGS to the flags of
# the real run (for example -race) so that compile result is reused.
set -euo pipefail

map="$1"
mode="${2:-}"
list_flags="${GO_TEST_LIST_FLAGS:-}"

fail() {
  echo "go-test-shard: $*" >&2
  exit 2
}

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
packages="$(cd "$root/backend-go" && go list ./...)"

trim() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  printf '%s' "${s%"${s##*[![:space:]]}"}"
}

names=()
regexes=()
parts=()
while IFS= read -r entry; do
  entry="$(trim "$entry")"
  [ -n "$entry" ] || continue
  name="${entry%%=*}"
  rest="${entry#*=}"
  [ -n "$name" ] || fail "entry without a name: $entry"
  for existing in ${names[@]+"${names[@]}"}; do
    [ "$existing" != "$name" ] || fail "duplicate shard name '$name'"
  done
  names+=("$name")
  regexes+=("${rest%%:*}")
  if [[ "$rest" == *:* ]]; then
    part="${rest#*:}"
    [[ "$part" =~ ^([1-9][0-9]*)/([1-9][0-9]*)$ ]] || fail "bad part '$part' in '$entry' (expected k/n)"
    [ "${BASH_REMATCH[1]}" -le "${BASH_REMATCH[2]}" ] || fail "part $part exceeds its own total in '$entry'"
    parts+=("$part")
  else
    parts+=("")
  fi
done <<< "$map"
[ "${#names[@]}" -gt 1 ] || fail "the shard map needs at least two shards"

catch_all=""
for i in ${names[@]+"${!names[@]}"}; do
  if [ -z "${regexes[$i]}" ]; then
    [ -z "$catch_all" ] || fail "more than one catch-all ('$catch_all', '${names[$i]}')"
    [ -z "${parts[$i]}" ] || fail "the catch-all cannot have parts"
    catch_all="${names[$i]}"
    catch_all_index="$i"
  fi
done

# owner <package>: the first shard whose regex claims the package.
owner() {
  local pkg="$1" i
  for i in ${regexes[@]+"${!regexes[@]}"}; do
    [ -n "${regexes[$i]}" ] || continue
    if [[ "$pkg" =~ ${regexes[$i]} ]]; then echo "${names[$i]}"; return; fi
  done
  if [ -n "$catch_all" ]; then
    echo "$catch_all"
  else
    fail "no shard claims $pkg; add a regex or a catch-all entry"
  fi
}

# claim <package>: index of the first regex entry that matches, or -1 when the catch-all takes it.
claim() {
  local pkg="$1" i
  for i in ${regexes[@]+"${!regexes[@]}"}; do
    [ -n "${regexes[$i]}" ] || continue
    if [[ "$pkg" =~ ${regexes[$i]} ]]; then echo "$i"; return; fi
  done
  [ -n "$catch_all" ] || fail "no shard claims $pkg; add a regex or a catch-all entry"
  echo -1
}

if [ "$mode" = "--check" ]; then
  # Every split must be complete, or its missing tests would never run.
  for i in ${parts[@]+"${!parts[@]}"}; do
    [ -n "${parts[$i]}" ] || continue
    total="${parts[$i]#*/}"
    for k in $(seq 1 "$total"); do
      found=0
      for j in ${parts[@]+"${!parts[@]}"}; do
        [ "${regexes[$j]}" = "${regexes[$i]}" ] && [ "${parts[$j]}" = "$k/$total" ] && found=1
      done
      [ "$found" = 1 ] || fail "split of '${regexes[$i]}' is incomplete: part $k/$total is missing"
    done
  done
  total=0
  while read -r pkg; do
    owner "$pkg" >/dev/null
    total=$((total + 1))
  done <<< "$packages"
  for i in ${names[@]+"${!names[@]}"}; do
    count=0
    while read -r pkg; do
      if [ -z "${regexes[$i]}" ]; then
        [ "$(owner "$pkg")" = "${names[$i]}" ] && count=$((count + 1))
      elif [[ "$pkg" =~ ${regexes[$i]} ]]; then
        count=$((count + 1))
      fi
    done <<< "$packages"
    note=""
    [ -z "${parts[$i]}" ] || note=" (tests split ${parts[$i]})"
    [ "$count" -gt 0 ] || fail "shard '${names[$i]}' selects no package; remove it from the matrix"
    echo "${names[$i]}: $count package(s)$note"
  done
  echo "packages=$total shards=${#names[@]}"
  exit 0
fi

[ -n "$mode" ] || { echo "usage: $0 '<shard map>' <shard>|--check" >&2; exit 64; }
index=""
for i in ${names[@]+"${!names[@]}"}; do [ "${names[$i]}" = "$mode" ] && index="$i"; done
[ -n "$index" ] || fail "unknown shard '$mode'"

selected=()
while read -r pkg; do
  first="$(claim "$pkg")"
  if [ "$first" = "$index" ]; then
    selected+=("$pkg")
  elif [ "$first" = "-1" ]; then
    # The catch-all takes what no regex claimed.
    if [ "$index" = "$catch_all_index" ]; then selected+=("$pkg"); fi
  elif [ -n "${regexes[$index]}" ] && [ "${regexes[$first]}" = "${regexes[$index]}" ]; then
    # A split repeats its regex in every part, so each part takes the same packages.
    selected+=("$pkg")
  fi
done <<< "$packages"
[ "${#selected[@]}" -gt 0 ] || fail "shard '$mode' selects no package; remove it from the matrix"

part="${parts[$index]}"
if [ -z "$part" ]; then
  echo "${selected[*]}"
  exit 0
fi

k="${part%/*}"
n="${part#*/}"
chosen=()
for pkg in "${selected[@]}"; do
  tests="$(cd "$root/backend-go" && go test $list_flags -list '.*' "$pkg" | grep -E '^Test[A-Za-z0-9_]*$' | sort)"
  [ -n "$tests" ] || fail "$pkg has no tests to split"
  while read -r test; do
    chosen+=("$test")
  done <<< "$(awk -v k="$k" -v n="$n" '(NR - 1) % n == k - 1' <<< "$tests")"
done
[ "${#chosen[@]}" -gt 0 ] || fail "part $part of shard '$mode' selects no test"
pattern="^($(IFS='|'; echo "${chosen[*]}"))$"
echo "-run $pattern ${selected[*]}"

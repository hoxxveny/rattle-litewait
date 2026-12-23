#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# Changed from upstream's bazel/run_tests.sh by the Rattle Litewait authors: it takes a filter, shows what a test
# printed only if the test fails, limits the size of files, and prints colours when RL_COLOR=1.
#
# run-tests.sh HARNESS IO_HARNESS LIST SECONDS [FILTER]: runs each test in a process of its own. LIST is the output
# of `rattle test-list`. FILTER keeps the tests whose name has that text.
# Exits with 0 if every test passed, 1 if one failed, or 3 if there was none to run.
set -eu
harness=$(realpath -e "$1")
io_harness=$(realpath -e "$2")
list=$3 seconds=$4 filter=${5:-}

green="" red="" dim="" plain=""
if [ "${RL_COLOR:-}" = 1 ]; then green=$'\e[32m' red=$'\e[31m' dim=$'\e[2m' plain=$'\e[0m'; fi

# A harness exits with 50 after a test returns, with 51 if its result is a failure, or with 52 if it lacks the test.
# A panic raises SIGILL, and running out of stack or memory raises SIGTRAP.
reason_for() {
  case $1 in
    50) echo "didn't panic" ;;
    51) echo "returned an error" ;;
    52) echo "isn't in the test program, which is a bug in rattle-litewait" ;;
    124) echo "timed out after $seconds s" ;;
    132) echo "panicked" ;;
    133) echo "ran out of stack or memory" ;;
    139) echo "crashed (SIGSEGV)" ;;
    153) echo "wrote more than 256 MB" ;;
    *) echo "ended with status $1" ;;
  esac
}

# Each byte as a space and two digits, since a variable can't hold every byte.
hexadecimal() { od -An -v -tx1 | tr -d '\n'; }

# Whether the panic's message has this hexadecimal text. It follows the last "panicked: " or
# "panicked at LOCATION:" that starts a line, or else the first one.
has_message() {
  local all start message
  all=" 0a$(hexadecimal < "$errors")"
  start="$(printf panicked | hexadecimal)( 3a 20|$(printf ' at ' | hexadecimal)( 0[^a]| [^0].)* 3a 0a)"
  message=$(sed -nE "s/.* 0a$start//p; t; s/$start/:/; s/.*://p" <<< "${all% 0a}")
  [[ $message == *"$(sed 's/../ &/g' <<< "$1")"* ]]
}

# A crash needs no core file. Where a program collects them, as in WSL2, a limit of 0 has no effect and each crash waits
# seconds for it, but Linux skips the program for a limit of 1 byte.
uncollected() {
  if command -v prlimit > /dev/null; then exec prlimit --core=1 "$@"; fi
  ulimit -c 0; exec "$@"
}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
errors=$work/stderr printed=$work/stdout

show() {
  [ -s "$2" ] || return 0
  printf '        %s:\n' "$1"
  head -c 20000 "$2" | tr -d '\000' | awk '{ print "        | " $0 }'
  [ "$(stat -c %s "$2")" -le 20000 ] || echo "        | (the rest is left out)"
}

passed=0 failed=0 ignored=0 skipped=0
while read -r id name expected text; do
  if [[ $name != *"$filter"* ]]; then
    skipped=$((skipped + 1))
    continue
  fi
  if [ "$expected" = ignored ]; then
    echo "${dim}ignored $name$plain"
    ignored=$((ignored + 1))
    continue
  fi

  for executable in "$harness" "$io_harness"; do
    # The outer redirection hides only the shell's own report of a signal.
    status=0
    { (ulimit -f 262144; uncollected timeout "$seconds" "$executable" "$id") \
      < /dev/null > "$printed" 2> "$errors"; } 2> /dev/null || status=$?
    # With no test that has io clauses, the second harness is an empty file.
    [ $status = 52 ] && [ -s "$io_harness" ] || break
  done

  reason=
  case $expected:$status in
    :50) ;;
    panics:132) has_message "$text" || reason="panicked without the expected message" ;;
    *) reason=$(reason_for $status) ;;
  esac

  if [ -z "$reason" ]; then
    echo "${green}ok$plain      $name"
    passed=$((passed + 1))
  else
    echo "${red}FAILED$plain  $name: $reason"
    show "it printed" "$printed"
    show "its errors" "$errors"
    failed=$((failed + 1))
  fi
done < "$list"

summary="$passed passed, $failed failed"
[ $ignored = 0 ] || summary+=", $ignored ignored"
[ $skipped = 0 ] || summary+=", $skipped filtered out"
echo "$summary"
[ $failed = 0 ] || exit 1
[ $passed != 0 ] || exit 3

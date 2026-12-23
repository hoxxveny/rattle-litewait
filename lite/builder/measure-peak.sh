#!/bin/bash
# peak.sh LOG CMD... : runs CMD; every 0.5 s records (1) the summed RSS of its processes (threads not double
# counted) and (2) system-wide RAM used + swap used. Logs both peaks in MB.
log=$1; shift
base=$(free -m | awk '/^Mem/ {m=$3} /^Swap/ {s=$3} END {print m+s}')
"$@" > "$log" 2>&1 &
pid=$!
peak=0; sys=0
while kill -0 $pid 2>/dev/null; do
  kb=0
  for p in $(pstree -pT $pid 2>/dev/null | grep -o '([0-9]\+)' | tr -d '()'); do
    r=$(awk '/^VmRSS/{print $2}' /proc/$p/status 2>/dev/null); kb=$((kb+${r:-0}))
  done
  [ $kb -gt $peak ] && peak=$kb
  now=$(free -m | awk '/^Mem/ {m=$3} /^Swap/ {s=$3} END {print m+s}')
  [ $now -gt $sys ] && sys=$now
  sleep 0.5
done
wait $pid; rc=$?
echo "EXIT=$rc PEAK_RSS_MB=$((peak/1024)) PEAK_RAM_PLUS_SWAP_ABOVE_BASELINE_MB=$((sys-base))" >> "$log"

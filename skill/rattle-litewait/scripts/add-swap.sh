#!/usr/bin/env bash
# sudo add-swap.sh [GIGABYTES] [--permanent|--until-reboot]   (default: 16)
#
# Gives a low-RAM PC room for Rattle's big steps: a compressed swap in RAM (zram, fast) in front of a swap file on
# disk (slow but large). It asks whether to keep the file after a reboot, unless you pass one of the two options.
#
# How much: building the compiler from source took up to about 10 GB of RAM and swap together on our 8 GB machine
# (docs/BUILDING.md), so 8 GB of RAM and 16 GB of swap leave plenty of room. Unproved builds of your own programs
# need no swap.
# Undo: sudo swapoff /swapfile-rattle && sudo rm /swapfile-rattle   (and delete its line in /etc/fstab, if you kept it)
set -euo pipefail
GB=16 KEEP=ask
for word; do
  case $word in
    --permanent) KEEP=y ;;
    --until-reboot) KEEP=n ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    *[!0-9]*|0*) echo "usage: sudo add-swap.sh [GIGABYTES] [--permanent|--until-reboot]" >&2; exit 2 ;;
    *) GB=$word ;;
  esac
done
FILE=/swapfile-rattle
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
active=$(swapon --show=NAME --noheadings)

# 1. zram: half of RAM, compressed with zstd, used first.
if [ ! -e /sys/block/zram0 ]; then modprobe zram 2>/dev/null || true; fi
if grep -q zram0 <<< "$active"; then
  echo "zram swap is already on"
elif [ -e /sys/block/zram0 ]; then
  half_kb=$(( $(awk '/^MemTotal/ {print $2}' /proc/meminfo) / 2 ))
  echo zstd > /sys/block/zram0/comp_algorithm 2>/dev/null || true
  if echo "${half_kb}K" > /sys/block/zram0/disksize 2>/dev/null; then
    mkswap /dev/zram0 >/dev/null && swapon -p 100 /dev/zram0 && echo "zram swap on (${half_kb} KiB)"
  else
    echo "zram is in use for something else; using only the swap file"
  fi
else
  echo "zram not available here (normal on WSL2); using only the swap file"
fi

# 2. The swap file on disk, used after zram.
if grep -qx "$FILE" <<< "$active"; then
  echo "swap file already on: $FILE"
else
  avail_gb=$(df -Pk / | awk 'NR==2 {print int($4/1024/1024)}')
  [ "$avail_gb" -gt $((GB + 5)) ] || { echo "only ${avail_gb} GB free on /; need $((GB + 5))"; exit 1; }
  rm -f "$FILE"
  (umask 077; fallocate -l "${GB}G" "$FILE" 2>/dev/null || dd if=/dev/zero of="$FILE" bs=1M count=$((GB * 1024)) status=progress)
  chmod 600 "$FILE"
  mkswap "$FILE" >/dev/null
  swapon -p 10 "$FILE"
  echo "swap file on: $FILE (${GB} GB)"
fi

swapon --show
free -h
if [ $KEEP = ask ]; then read -r -p "Keep the swap file after reboot? [y/N] " KEEP || KEEP=n; fi
if [ "${KEEP,,}" = y ] && ! grep -q "^$FILE " /etc/fstab; then
  echo "$FILE none swap sw,pri=10 0 0" >> /etc/fstab && echo "added to /etc/fstab"
fi

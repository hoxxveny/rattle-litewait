#!/usr/bin/env bash
# lowmem-bootstrap.sh RATTLE_REPO [OPTION...]
#
# Builds Anthropic's Rattle compiler from source on a PC with little RAM. It calls the functions of upstream's own
# rattle/bootstrap/steps.sh, in upstream's order, but queues the parallel steps so that few run at a time.
# The same steps gave a working compiler on 2 cores and 8 GB of RAM, in about 6 hours with --optimize.
# docs/BUILDING.md has every measured time and size, and says which parts of this script were tested.
#
#   (default)     stages 0 to 2: build/rattle-stage2, the whole compiler, unoptimized
#   --optimize    also stages 3 to 5: build/rattle, the compiler built by itself at O3, and the check that
#                 stages 4 and 5 are equal byte for byte
#   --dry-run     check the machine, show what is done and what is left, and change nothing
#   --clean       forget earlier work and start again
#   --toolchain auto|upstream|local
#                 upstream: the Rust nightly that antt pins, with rustup's musl target (needs static.rust-lang.org)
#                 local:    stable Rust 1.97.0 and a musl std that build-musl-std.sh makes; this is what we tested
#                 auto:     upstream if it can be downloaded, else local
#   --kit DIR     where build-musl-std.sh's toolchain is or goes (default: RATTLE_REPO/rattle/build/lowmem/musl-kit)
#
# Run the same command again after a crash, a reboot or Ctrl-C: it goes on from the last finished step. The one
# exception is the end of stage 1 (surveying and machine code, about 80 minutes for us), which starts again.
#
# Chosen from your RAM and cores, or set them yourself: JOBS (antt processes at once in stage 1), SLOTS (compiler
# steps at once in stages 2 to 5), JOB_MEMORY (GiB for each antt job before it is tried again alone),
# LOWMEM_ANTT_THREADS, HEARTBEAT (seconds between progress lines).
set -euo pipefail

usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; }
die() { printf 'lowmem-bootstrap: %s\n' "$*" >&2; exit 1; }
say() { printf '[%s] %s\n' "$(date +%T)" "$*"; }

BUILDER=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
REPO='' OPTIMIZE='' DRY='' CLEAN='' TOOLCHAIN=auto KIT_DIR=''
while [ $# -gt 0 ]; do
  case $1 in
    --optimize) OPTIMIZE=1 ;;
    --dry-run) DRY=1 ;;
    --clean) CLEAN=1 ;;
    --toolchain) TOOLCHAIN=${2:?--toolchain needs a value}; shift ;;
    --kit) KIT_DIR=${2:?--kit needs a folder}; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option $1 (see --help)" ;;
    *) [ -z "$REPO" ] || die "only one RATTLE_REPO"; REPO=$1 ;;
  esac
  shift
done
[ -n "$REPO" ] || { usage >&2; exit 2; }
case $TOOLCHAIN in auto|upstream|local) ;; *) die "--toolchain takes auto, upstream or local" ;; esac
REPO=$(cd "$REPO" && pwd)
R=$REPO/rattle
[ -f "$R/bootstrap/steps.sh" ] || die "$REPO is not a checkout of https://github.com/anthropics/rattle"
[ -d "$REPO/x86-model" ] || die "$REPO has no x86-model folder; use a whole checkout"
case $REPO$BUILDER$KIT_DIR in *[[:space:]]*) die "upstream's scripts can't take a path with spaces in it" ;; esac
S=$R/build/lowmem
KIT_DIR=${KIT_DIR:-$S/musl-kit}
problems=0
problem() { echo "  [FAIL] $*"; problems=$((problems + 1)); }
okay()    { echo "  [ok]   $*"; }
caution() { echo "  [warn] $*"; }

finished() { [ -f "$S/done/$1" ]; }

# ---------------------------------------------------------------- this machine
# Where the numbers come from (docs/BUILDING.md): the biggest step's processes took 6.1 GB resident together, and
# RAM + swap in use rose by up to 9.0 GB over the idle machine's, in the image step. Everything on disk took
# about 9 GB.
echo "This machine"
if [ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] && grep -qw avx2 /proc/cpuinfo; then okay "x86-64 Linux with AVX2"
else problem "needs x86-64 Linux with AVX2 (on Windows: WSL2)"; fi
kib() { awk -v key="$1:" '$1 == key {print $2}' /proc/meminfo; }
ram_mb=$(($(kib MemTotal) / 1024)) swap_mb=$(($(kib SwapTotal) / 1024)) cores=$(nproc)
if [ $((ram_mb + swap_mb)) -lt 11500 ]; then
  problem "RAM + swap is $(((ram_mb + swap_mb) / 1024)) GiB; this needs about 12. Add swap: sudo $BUILDER/../setup/add-swap.sh"
elif [ "$ram_mb" -lt 7000 ]; then
  caution "RAM ${ram_mb} MB, swap ${swap_mb} MB. Our run had 8 GB of RAM; with less, expect much more swapping"
elif [ $((ram_mb + swap_mb)) -lt 15000 ]; then
  caution "RAM ${ram_mb} MB, swap ${swap_mb} MB: enough by our measurements, but close. 16 GB in all is safer"
else okay "RAM ${ram_mb} MB, swap ${swap_mb} MB"; fi
[ "$(cat /proc/sys/vm/overcommit_memory)" != 2 ] || problem "vm.overcommit_memory is 2, but antt reserves large address ranges; set it to 0"
free_mb=$(df -Pm "$R" | awk 'NR==2 {print $4}')
if finished stage1; then want_mb=5000; else want_mb=12000; fi
if [ "$free_mb" -ge "$want_mb" ]; then okay "$((free_mb / 1024)) GB of free disk"
else problem "only ${free_mb} MB of free disk where the build goes; it needs about ${want_mb}"; fi
for tool in cargo:"Rust from https://rustup.rs" rustup:"Rust from https://rustup.rs" gcc:build-essential flock:util-linux python3:python3 \
  git:git basenc:"coreutils 8.31 or later" sha256sum:coreutils; do
  command -v "${tool%%:*}" >/dev/null || problem "no ${tool%%:*} (install ${tool#*:})"
done

# An antt job may take JOB_MEMORY GiB, and two at once fitted in 8 GB (with little swap). A compiler step took
# under 0.5 GB in stages 2 to 5.
fit() { local n=$(($1 / $2)); if [ "$n" -gt "$cores" ]; then n=$cores; fi; if [ "$n" -lt 1 ]; then n=1; fi; echo "$n"; }
export JOBS=${JOBS:-$(fit "$ram_mb" 3900)}
SLOTS=${SLOTS:-$(fit "$ram_mb" 1500)}
export JOB_MEMORY=${JOB_MEMORY:-4}
export LOWMEM_PROCESS_MEMORY=${LOWMEM_PROCESS_MEMORY:-48GiB}   # antt's own limit; above RAM, so that swap can be used
export LOWMEM_ANTT_THREADS=${LOWMEM_ANTT_THREADS:-$((cores < 2 ? 1 : 2))}
export LOWMEM_CHECK_FLAGS=${LOWMEM_CHECK_FLAGS:-"-j $LOWMEM_ANTT_THREADS --process-memory $LOWMEM_PROCESS_MEMORY"}
HEARTBEAT=${HEARTBEAT:-300}
echo "  Settings: JOBS=$JOBS JOB_MEMORY=$JOB_MEMORY LOWMEM_ANTT_THREADS=$LOWMEM_ANTT_THREADS SLOTS=$SLOTS (cores: $cores)"

# ---------------------------------------------------------------- plan
STEPS=(edits toolchain antt sources stage1 stage2 image link2)
[ -z "$OPTIMIZE" ] || STEPS+=(stage3 stage4 stage5 compare)
declare -A ABOUT=(
  [edits]="four small edits to upstream's scripts (no-ops unless this script sets their variables)|seconds"
  [toolchain]="Rust, and its musl target|1-2 min"
  [antt]="stage 0: Cargo builds antt, the proof checker|21 min"
  [sources]="generated sources: call table, listings, hashes, mounts|under 1 min"
  [stage1]="stage 1: antt compiles a first, slow compiler (long silences are normal)|about 4.5 h"
  [stage2]="stage 2: that compiler compiles the whole compiler, 209 crates|26 min"
  [image]="Cargo links antt into one static image (fat LTO; the most memory)|20 min"
  [link2]="stage 2's link: build/rattle-stage2|seconds"
  [stage3]="stage 3: a dev build, by stage 2|10 min"
  [stage4]="stage 4: an O3 build, by stage 3|8 min"
  [stage5]="stage 5: the same again, by stage 4|10 min"
  [compare]="stages 4 and 5 have to be equal, byte for byte: build/rattle|seconds")

# Work is only good for the sources that it was made from.
fingerprint() {
  (cd "$REPO" && find rattle antt x86-model \( -path rattle/build -o -path '*/target' -o -name .git -o -name '*.log' \) -prune -o -type f -print0 |
    sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
}
if [ -n "$CLEAN" ] && [ -z "$DRY" ]; then
  rm -rf "$S/done" "$S/steps" "$S/fingerprint" "$S/antt-cache" "$R"/build/stage{1..5} "$R"/build/rattle{,-stage2}
fi
echo "Steps (times are from our 2-core, 8 GB machine)"
for step in "${STEPS[@]}"; do
  if [ -z "$CLEAN" ] && finished "$step"; then mark="done"; else mark="todo"; fi
  printf '  [%s] %-9s %s (%s)\n' "$mark" "$step" "${ABOUT[$step]%%|*}" "${ABOUT[$step]#*|}"
done
if [ -z "$CLEAN" ] && [ -f "$S/fingerprint" ] && [ "$(fingerprint)" != "$(cat "$S/fingerprint")" ]; then
  problem "the sources changed since the earlier work in rattle/build, so it can't be used. Start again with --clean"
fi

if [ -n "$DRY" ]; then
  finished edits || python3 -I "$BUILDER/apply-lowmem-edits.py" --check "$REPO" | sed 's/^/  /'
  [ $problems = 0 ] || die "$problems problem(s) above; nothing was changed"
  echo "Dry run: nothing was changed."
  exit 0
fi
[ $problems = 0 ] || die "fix the $problems problem(s) above first"

# ---------------------------------------------------------------- state, lock, log, heartbeat
mkdir -p "$S"/{done,steps,slots}
exec 8> "$S/lock"
flock -n 8 || die "another run, or steps that one left behind, still works in $R/build. Wait for it, or end it"
rm -f "$S/failed"
export LOWMEM_STATE=$S LOWMEM_SLOTS=$SLOTS LOWMEM_PID=$$ ANTT_CACHE_DIR=$S/antt-cache
export RUN_UNDER=$BUILDER/run-step.sh
mkdir -p "$ANTT_CACHE_DIR"
exec > >(trap '' INT; exec 8>&-; exec tee -a "$S/log") 2>&1
CURRENT=starting

# How far the current step is.
progress() {
  local w=$R/build/stage1/bootstrap.work n total stage
  count() { find "$w" -maxdepth 1 -type f -regextype posix-extended -regex ".*/$1" -printf . | wc -c; }
  case $1 in
    stage1)
      [ -d "$w" ] || return 0
      total=$(find "$w" -maxdepth 1 -name 'Syntax*.list' -printf . | wc -c)
      if [ -f "$w/Count" ]; then echo "machine code: $(count 'Piece[0-9]+') of $(cat "$w/Count") pieces"
      elif [ -f "$w/Main" ]; then echo "survey: $(count 'Survey[^.]*') batches so far"
      elif [ -f "$w/Ends" ]; then echo "MIR: $(count 'Mir[0-9]+') of $(grep -oE '[0-9]+' "$w/Ends" | wc -l) batches"
      elif [ "$(count 'Crate_[a-z0-9_]+')" -gt 0 ]; then echo "names: $(count 'Crate_[a-z0-9_]+') of $(wc -l < "$R/build/stage1/bootstrap.crates") crates"
      else echo "syntax: $(count 'Syntax[a-z0-9_]+') of $total batches"; fi ;;
    stage[2-5])
      stage=$R/build/$1
      n=$(find "$stage" -maxdepth 1 -name '*.object' -printf . 2>/dev/null | wc -c)
      echo "$n of 209 crates' objects" ;;
  esac
}
(
  exec 8>&-
  trap 'kill "$nap" 2>/dev/null; exit 0' TERM
  while sleep "$HEARTBEAT" & nap=$!; wait "$nap" && kill -0 $$ 2>/dev/null; do
    now=$(cat "$S/current" 2>/dev/null || true)
    say "still working on ${now:-it}: $(progress "$now" 2>/dev/null) | $(free -m | awk '/^Mem/ {printf "RAM %d of %d MB", $3, $2} /^Swap/ {printf ", swap %d of %d MB", $3, $2}'), $(df -Pm "$R" | awk 'NR==2 {print int($4/1024)}') GB disk free"
  done
) &
heartbeat=$!
end() {
  local code=$?
  # Only the heartbeat, which this script started. Queued steps see that this process is gone, and stop.
  kill "$heartbeat" 2>/dev/null || true
  [ $code = 0 ] || say "Stopped in step '$CURRENT' (exit $code). Run the same command again to go on from there. Log: $S/log"
}
trap end EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# upstream 'COMMANDS': runs them with upstream's functions, in rattle/, as bootstrap.sh would.
upstream() {
  (cd "$R" && bash -c 'set -euo pipefail; shopt -s inherit_errexit; source bootstrap/steps.sh; '"$1")
}

# do_step NAME: runs step_NAME unless it's finished.
do_step() {
  local start code=0
  if finished "$1"; then return; fi
  CURRENT=$1; echo "$1" > "$S/current"
  say "== $1: ${ABOUT[$1]%%|*} (for us: ${ABOUT[$1]#*|})"
  start=$(date +%s)
  # Not under `if` or `||`, which would turn off errexit inside.
  set +e; (set -e; "step_$1"); code=$?; set -e
  if [ $code != 0 ]; then
    [ ! -s "$S/failed" ] || { echo "Failed compiler steps:"; cat "$S/failed"; }
    # The steps that already run end first, so that a new run can't meet them.
    for ((i = 0; i < SLOTS; i++)); do flock "$S/slots/$i" true; done
    exit $code
  fi
  date '+%F %T' > "$S/done/$1"
  say "== $1 finished in $((($(date +%s) - start) / 60)) min"
}

# ---------------------------------------------------------------- the steps
step_edits() {
  python3 -I "$BUILDER/apply-lowmem-edits.py" "$REPO"
  # build_image clears the environment, so a configuration file is what limits Cargo's jobs there.
  if ! grep -qs 'rattle-litewait lowmem' "$REPO/.cargo/config.toml"; then
    mkdir -p "$REPO/.cargo"
    printf '# rattle-litewait lowmem: one rustc at a time. Delete this file to go back to upstream'\''s settings.\n[build]\njobs = 1\n' \
      >> "$REPO/.cargo/config.toml"
  fi
  fingerprint > "$S/fingerprint"
}

pinned=$(sed -n 's/^channel = "\(.*\)"/\1/p' "$REPO/antt/rust-toolchain.toml")
step_toolchain() {
  local kind=$TOOLCHAIN
  if [ "$kind" != local ]; then
    if rustup toolchain install "$pinned" --profile minimal --target x86_64-unknown-linux-musl; then kind=upstream
    elif [ "$kind" = auto ]; then echo "Can't download $pinned, so this uses stable Rust and builds its musl std here."; kind=local
    else return 1; fi
  fi
  if [ $kind = local ] && [ ! -f "$KIT_DIR/env.sh" ]; then "$BUILDER/build-musl-std.sh" "$KIT_DIR"; fi
  if [ $kind = local ]; then
    # shellcheck source=/dev/null
    (source "$KIT_DIR/env.sh"; printf 'local\n%s\n%s\n' "$KIT_DIR" "$(rustc -V)")
  else printf 'upstream\n\n%s\n' "$(rustup run "$pinned" rustc -V)"; fi > "$S/toolchain.new"
  mv "$S/toolchain.new" "$S/toolchain"
}

step_antt() {
  if [ "$kind" = upstream ]; then upstream build_antt; return; fi
  # What we ran: a plain build for this machine's own libc. The kit's cargo doesn't read rust-toolchain.toml.
  # RUSTC_WRAPPER, RUSTFLAGS and CARGO_BUILD_TARGET could come from your environment.
  env -u RUSTC_WRAPPER -u RUSTFLAGS -u CARGO_ENCODED_RUSTFLAGS -u CARGO_BUILD_TARGET -C "$REPO/antt" \
    CARGO_TARGET_DIR="$R/build/cargo/host" cargo build --release --locked --package antt
  install -D "$R/build/cargo/host/release/antt" "$R/build/cargo/release/antt"
}

step_sources() { upstream 'generate_sources; bootstrap/mounts/generate.sh'; }

step_stage1() {
  mkdir -p "$R/build/stage1"
  upstream 'compile_with_antt build/stage1/bootstrap'
}

step_stage2() {
  mkdir -p "$R/build/stage2"
  upstream 'compile_with_prover build/stage1/bootstrap build/stage2'
}

step_image() {
  # build_image works offline, so its crates (and their checksums) are fetched first.
  # shellcheck disable=SC2016  # upstream's variables, for the inner shell
  upstream 'lay_out_image; env -C ../antt cargo fetch --manifest-path "$PWD/$workspace/Cargo.toml" --target $musl; build_image'
}

# link_stage N COMPILER
# shellcheck disable=SC2016
link_stage() { upstream "link $2 build/stage$1 rattle --image "'$image'; }

step_link2() {
  link_stage 2 build/stage1/bootstrap
  install "$R/build/stage2/rattle" "$R/build/rattle-stage2"
}

step_stage3() {
  mkdir -p "$R/build/stage3"
  upstream 'optimize build/stage2/rattle build/stage3'
  link_stage 3 build/stage2/rattle
}
at_o3() {
  mkdir -p "$R/build/stage$1"
  upstream "optimize build/stage$2/rattle build/stage$1 -O3 --profile compiler/cli/rattle/profile.txt"
  link_stage "$1" "build/stage$2/rattle"
}
step_stage4() { at_o3 4 3; }
step_stage5() { at_o3 5 4; }
step_compare() {
  diff --recursive --brief "$R/build/stage4" "$R/build/stage5" || { echo "stages 4 and 5 differ, so something is wrong with this compiler"; return 1; }
  install "$R/build/stage5/rattle" "$R/build/rattle"
}

# ---------------------------------------------------------------- run
say "Log: $S/log. Each compiler step's time and memory: $S/steps.log"
do_step edits
do_step toolchain
{ read -r kind; read -r KIT_DIR; read -r rust; } < "$S/toolchain"
if [ "$kind" = local ]; then
  # shellcheck source=/dev/null
  source "$KIT_DIR/env.sh"
fi
say "Rust: $rust ($kind toolchain)"
for step in "${STEPS[@]:2}"; do do_step "$step"; done
rm -f "$S/current"

if [ -n "$OPTIMIZE" ]; then result=$R/build/rattle what="Stages 4 and 5 are equal"
else result=$R/build/rattle-stage2 what="This is stage 2: complete, but slower than an optimized build (--optimize)"; fi
say "Done. The compiler is $result. $what. No theorem covers it."
sha256sum "$result"
echo "Next, to pack it for other PCs:"
echo "  $BUILDER/collect-notices.sh $REPO notices$([ "$kind" = upstream ] || echo " --kit $KIT_DIR")"
echo "  $BUILDER/make-bundle.sh $REPO --compiler $result --notices notices"

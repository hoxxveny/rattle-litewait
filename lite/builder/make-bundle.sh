#!/usr/bin/env bash
# make-bundle.sh RATTLE_REPO --notices DIR [OPTION...]
#
# Packs a Rattle compiler, the standard library's built files and Rattle Litewait, so that other PCs need no bootstrap.
# It needs no Bazel and under 1 GB of RAM, and takes a few minutes. Run it once, on the PC that has the compiler.
#
#   RATTLE_REPO        a checkout of https://github.com/anthropics/rattle, at the commit the compiler was built from
#   --notices DIR      the licences of what is linked into the compiler, from collect-notices.sh. Required: nobody
#                      may redistribute the compiler without them
#   --compiler FILE    the compiler (default: RATTLE_REPO/rattle/build/rattle, else build/rattle-stage2)
#   --stage N          which bootstrap stage made it (default: from its name; build/rattle is 5)
#   --proofs DIR       a finished folder of the library's proofs, for `rattle-litewait verify`
#   --level dev|O3     how to compile the library's .rts files (default: dev, like upstream's dev builds; O3 is slower)
#   --commit SHA       upstream's commit, if RATTLE_REPO is not a git checkout
#   --lite-rev REV     take Rattle Litewait's own files from this commit of its repository, not from the working folder
#   --out DIR          where the results go (default: ./dist)
#
# The bundle:
#   bin/rattle, bin/rattle-litewait, libexec/, examples/, setup/
#   lib/*.{rti,rtc,rtb,rtg,rts}   the standard library
#   lib/mir/*.rtm, lib/mir/ORDER  its MIR for the interpreter, and the order to pass it in
#   proofs/                       (with --proofs) checked logic, contracts and theorems, and the logic's sources
#   notices/, LICENSE, NOTICE
#   manifest.json                 where it all came from, and every file's sha256
#   SHA256SUMS
# Results: OUT/rattle-litewait-COMMIT-x86_64-linux.tar.gz (and .tar.zst, if zstd is installed), each with a .sha256. The
# same inputs on the same machine give the same bytes.
set -euo pipefail
shopt -s inherit_errexit nullglob
export LC_ALL=C
umask 022
log() { printf '\n== %s\n' "$*"; }
die() { printf 'make-bundle: %s\n' "$*" >&2; exit 1; }

BUILDER=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
LITE=$(dirname "$BUILDER")
REPO='' NOTICES='' COMPILER='' STAGE_NUMBER='' PROOFS='' LEVEL=dev COMMIT='' LITE_REV='' OUT=dist
while [ $# -gt 0 ]; do
  case $1 in
    --notices) NOTICES=${2:?$1 needs a folder}; shift ;;
    --compiler) COMPILER=${2:?$1 needs a file}; shift ;;
    --stage) STAGE_NUMBER=${2:?$1 needs a number}; shift ;;
    --proofs) PROOFS=${2:?$1 needs a folder}; shift ;;
    --level) LEVEL=${2:?$1 needs dev or O3}; shift ;;
    --commit) COMMIT=${2:?$1 needs a commit}; shift ;;
    --lite-rev) LITE_REV=${2:?$1 needs a commit}; shift ;;
    --out) OUT=${2:?$1 needs a folder}; shift ;;
    --with-checked) die "--with-checked is gone: pass a finished proofs folder with --proofs DIR (docs/BUILDING.md)" ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    -*) die "unknown option $1 (see --help)" ;;
    *) [ -z "$REPO" ] || die "only one RATTLE_REPO"; REPO=$1 ;;
  esac
  shift
done

# ---------------------------------------------------------------- inputs
[ -n "$REPO" ] || die "usage: make-bundle.sh RATTLE_REPO --notices DIR [OPTION...] (see --help)"
REPO=$(cd "$REPO" && pwd); R=$REPO/rattle
[ -f "$R/library/core/src/lib.rt" ] || die "$REPO is not a checkout of upstream's repository"
if [ -z "$COMPILER" ]; then
  for COMPILER in "$R/build/rattle" "$R/build/rattle-stage2" ''; do [ ! -x "$COMPILER" ] || break; done
  [ -n "$COMPILER" ] || die "no compiler in $R/build. Make one with lowmem-bootstrap.sh, or pass --compiler FILE"
fi
[ -x "$COMPILER" ] || die "$COMPILER is not an executable"
COMPILER=$(realpath "$COMPILER")
[ "$(head -c 4 "$COMPILER" | od -An -c | tr -d ' ')" = '177ELF' ] || die "$COMPILER is not a Linux executable"
if [ -z "$STAGE_NUMBER" ]; then
  if [[ $COMPILER =~ stage([1-5]) ]]; then STAGE_NUMBER=${BASH_REMATCH[1]}
  elif [ "$COMPILER" = "$R/build/rattle" ]; then STAGE_NUMBER=5
  else die "which stage is $COMPILER? Pass --stage N"; fi
fi
[[ $STAGE_NUMBER =~ ^[2-5]$ ]] || die "a bundle needs a compiler of stage 2 to 5 (stage 1 has no prover)"
case $LEVEL in dev|O3) ;; *) die "--level takes dev or O3" ;; esac
[ -n "$NOTICES" ] || die "pass --notices DIR (make it with collect-notices.sh); the compiler can't be redistributed without its notices"
NOTICES=$(cd "$NOTICES" && pwd)
for path in README.md crates rattle/LICENSE rattle/NOTICE rattle/bootstrap/LICENSE-MUSL antt/NOTICE.md antt/LICENSE toolchain x86-model; do
  [ -e "$NOTICES/$path" ] || die "$NOTICES has no $path, so it is not a finished notices folder"
done
if [ -z "$COMMIT" ]; then COMMIT=$(git -C "$REPO" rev-parse HEAD 2>/dev/null) || die "$REPO is not a git checkout; pass --commit SHA"; fi
[[ $COMMIT =~ ^[0-9a-f]{40}$ ]] || die "the upstream commit has to be 40 hexadecimal digits, not '$COMMIT'"
CRATES=(core os access global alloc heap std)   # each after those that it uses
if [ -n "$PROOFS" ]; then
  PROOFS=$(cd "$PROOFS" && pwd); missing=()
  for path in checked_logic checked_linux_logic {logic,linux}.{hashes,words}; do [ -e "$PROOFS/$path" ] || missing+=("$path"); done
  for c in "${CRATES[@]}"; do
    for x in contracts contracts.below contracts.layouts contracts.records theorem; do
      [ -s "$PROOFS/lib/$c.$x" ] || missing+=("lib/$c.$x")
    done
  done
  [ ${#missing[@]} = 0 ] || die "$PROOFS isn't finished. It lacks: ${missing[*]}"
fi

NAME=rattle-litewait-${COMMIT:0:12}-x86_64-linux
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd); STAGE=$OUT/$NAME
need_mb=$(($(du -sm "$COMPILER" "$NOTICES" ${PROOFS:+"$PROOFS"} | awk '{n += $1} END {print n}') * 2 + 200))
free_mb=$(df -Pm "$OUT" | awk 'NR==2 {print $4}')
[ "$free_mb" -ge "$need_mb" ] || die "only $free_mb MB free in $OUT; this can need up to $need_mb"
rm -rf "$STAGE"; mkdir -p "$STAGE"/{bin,lib/mir}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# ---------------------------------------------------------------- the compiler and the library
log "1. The compiler (stage $STAGE_NUMBER)"
install -m 755 "$COMPILER" "$STAGE/bin/rattle"
RATTLE=$STAGE/bin/rattle LIB=$STAGE/lib
ls -l "$RATTLE" | awk '{print "   " int($5 / 1000000) " MB"}'

log "2. The standard library ($LEVEL), with the steps and options of upstream's bazel/rules.bzl"
cd "$R"   # so that no path of this machine gets into an output
ALL=core,os,access,heap,global,alloc,std
step() { python3 -I "$BUILDER/timed.py" "$WORK/steps.log" "$RATTLE" "$1" --library-crates $ALL --crate-name "$2" --threads "${THREADS:-1}" "${@:3}"; }
# core first, and then as the build file lists them: the order changes the outputs.
uses() { [ "$1" = core ] || echo core; sed -En 's|^ *(deps = \[)?"//library/([^"]*)".*|\2|p' "library/$1/BUILD.bazel"; }
below=()
for c in "${CRATES[@]}"; do
  echo "   $c"
  faces=() codes=() for_constants=() root=library/$c/src/lib.rt
  for d in $(uses "$c"); do
    [ -f "$LIB/$d.rti" ] || die "library/$c uses $d, which isn't built yet: upstream's library changed"
    faces+=(--interface "$LIB/$d.rti"); codes+=(--codegen-interface "$LIB/$d.rtc")
  done
  step interface "$c" --output "$LIB/$c.rti" "${faces[@]}" "${codes[@]}" --codegen-output "$LIB/$c.rtc" "$root"
  step bodies "$c" --output "$LIB/$c.rtb" "${faces[@]}" "${codes[@]}" --export-output "$LIB/$c.rtg" "$root"
  if grep -q 'const_eval = True' "library/$c/BUILD.bazel"; then for_constants=("${codes[@]}"); fi
  step mir "$c" --output "$LIB/mir/$c.rtm" "${faces[@]}" "${for_constants[@]}" "$root"
  if [ "$LEVEL" = O3 ]; then step object "$c" --output "$LIB/$c.rts" "$LIB/$c.rtb" "${below[@]/%/.rtb}" -O3
  else step object "$c" --output "$LIB/$c.rts" "$LIB/$c.rtb" "${below[@]/%/.rtg}"; fi
  below+=("$LIB/$c")
done
printf '%s\n' "${CRATES[@]}" @program > "$LIB/mir/ORDER"
awk '{sub(/s$/, "", $5); sub(/MB$/, "", $6); t += $5; if ($6 + 0 > m) m = $6 + 0} END {printf "   %d steps, %.0f s, at most %d MB each\n", NR, t, m}' "$WORK/steps.log"

# ---------------------------------------------------------------- the proofs
if [ -n "$PROOFS" ]; then
  log "3. The library's proofs"
  # The proofs are of a library with these interfaces.
  for c in "${CRATES[@]}"; do for x in rti rtc; do
    [ ! -f "$PROOFS/rt/$c.$x" ] || cmp -s "$PROOFS/rt/$c.$x" "$LIB/$c.$x" || die "the proofs were made with another $c.$x than this compiler's"
  done; done
  P=$STAGE/proofs; mkdir -p "$P/lib" "$P/logic-src"
  cp -RL "$PROOFS/checked_logic" "$PROOFS/checked_linux_logic" "$P/"
  for c in "${CRATES[@]}"; do cp -L "$PROOFS/lib/$c".{contracts,contracts.below,contracts.layouts,contracts.records,theorem} "$P/lib/"; done
  for kind in logic linux; do
    cp "$PROOFS/$kind.hashes" "$P/"
    : > "$P/$kind.paths"
    while IFS= read -r line; do
      case $line in ''|--logic) continue ;; esac
      name=${line%%=*} from=${line#*=}
      [[ $name =~ ^[A-Za-z0-9_]+$ ]] && [ -d "$from" ] || die "$PROOFS/$kind.words has a line that isn't NAME=FOLDER: $line"
      if [ ! -d "$P/logic-src/$name" ]; then
        mkdir "$P/logic-src/$name"
        (cd "$from" && find -L . -type f \( -name '*.antt' -o -name 'LICEN[CS]E*' -o -name 'NOTICE*' \) -printf '%P\0' |
          xargs -0 -r cp -L --parents -t "$P/logic-src/$name")
        # The call table's licence headers are not in its files; upstream keeps them beside the folder.
        if [ -f "$from/../HEADERS" ]; then cp "$from/../HEADERS" "$P/logic-src/$name.HEADERS"; fi
      fi
      # The compiler compares these hashes with the ones that it holds.
      mapfile -t files < <(cd "$P/logic-src/$name" && find . -name '*.antt' -printf '%P\n' | sort)
      grep -qxF -- "$(bash bazel/hash_library.sh "$name" "$P/logic-src/$name" "${files[@]}")" "$P/$kind.hashes" ||
        die "the sources of the logic's library $name in $from are not those that $kind.hashes names"
      echo "$name=logic-src/$name" >> "$P/$kind.paths"
    done < "$PROOFS/$kind.words"
    cp "$P/$kind.paths" "$P/$kind.words"   # the name that rattle-litewait reads; paths start at proofs/
  done
  [ -f "$P/logic-src/RattleCallTable.HEADERS" ] || die "the call table's licence headers (HEADERS) are missing"
else
  log "3. No proofs (pass --proofs DIR to include them); 'rattle-litewait verify' won't work with this bundle"
fi

# ---------------------------------------------------------------- Rattle Litewait and the notices
log "4. Rattle Litewait, and the notices"
if [ -n "$LITE_REV" ]; then
  mkdir "$WORK/lite"
  (cd "$LITE/.." && git archive --format=tar "$LITE_REV" lite NOTICE) | tar -xf - -C "$WORK/lite"
  LITE=$WORK/lite/lite
  lite_commit=$(git -C "$BUILDER" rev-parse "$LITE_REV^{commit}")
else
  lite_commit=$(git -C "$BUILDER" rev-parse HEAD 2>/dev/null || echo unknown)
  [ -z "$(git -C "$BUILDER" status --porcelain -- .. 2>/dev/null)" ] || lite_commit+=" with uncommitted changes"
fi
cp "$LITE"/bin/* "$STAGE/bin/"; chmod 755 "$STAGE"/bin/*
for folder in libexec examples setup; do [ ! -d "$LITE/$folder" ] || cp -RL "$LITE/$folder" "$STAGE/$folder"; done
find "$STAGE" \( -name __pycache__ -o -name .rattle-litewait \) -prune -exec rm -rf {} +
cp "$LITE/README.md" "$STAGE/README-LITE.md"
cp "$LITE/../NOTICE" "$STAGE/NOTICE-LITE"
cp "$REPO/LICENSE" "$REPO/NOTICE" "$STAGE/"
cp -RL "$NOTICES" "$STAGE/notices"
chmod -R u=rwX,go=rX "$STAGE"

# ---------------------------------------------------------------- manifest and checksums
log "5. Manifest and checksums"
python3 -I - "$STAGE" <<PY
import hashlib, json, os, sys

stage = sys.argv[1]
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

files, first, saved = {}, {}, 0
for root, folders, names in os.walk(stage):
    folders.sort()
    for name in sorted(names):
        path = os.path.join(root, name)
        relative = os.path.relpath(path, stage)
        files[relative] = digest(path)
        # Most of checked_linux_logic is checked_logic again. A hard link keeps one copy, also in the archive.
        if relative.startswith("proofs/checked_"):
            size = os.path.getsize(path)
            if files[relative] in first and size:
                os.remove(path); os.link(first[files[relative]], path); saved += size
            else:
                first[files[relative]] = path
if saved:
    print(f"   hard links save {saved // 1_000_000} MB")

def line(path, default):
    try:
        with open(path, encoding="utf-8") as file:
            return file.readline().strip() or default
    except OSError:
        return default
memory = int(line("/proc/meminfo", "MemTotal: 0 kB").split()[1])
system = "unknown"
with open("/etc/os-release", encoding="utf-8") as file:
    for text in file:
        if text.startswith("PRETTY_NAME="):
            system = text.split("=", 1)[1].strip().strip('"')
number = int("$STAGE_NUMBER")
manifest = {
    "format": 2,
    "name": "$NAME",
    "upstream_repository": "https://github.com/anthropics/rattle",
    "upstream_commit": "$COMMIT",
    "rattle_sha256": files["bin/rattle"],
    "compiler": {
        "stage": number,
        "made_by": f"stage {number - 1}",
        "optimized": number >= 4,
        "proved": False,
        "rust": line(os.path.join(stage, "notices/toolchain/RUST-VERSION"), "unknown"),
        "byte_identical_to_upstream": "not checked",
    },
    "library": {"level": "$LEVEL", "crates": "${CRATES[*]}".split()},
    "proofs": os.path.isdir(os.path.join(stage, "proofs")),
    "rattle_litewait_commit": "$lite_commit",
    "builder": {"cpus": os.cpu_count(), "memory_mb": memory // 1024, "system": system},
    "files": files,
}
with open(os.path.join(stage, "manifest.json"), "w", encoding="utf-8") as file:
    json.dump(manifest, file, indent=2, sort_keys=False)
    file.write("\n")
files["manifest.json"] = digest(os.path.join(stage, "manifest.json"))
with open(os.path.join(stage, "SHA256SUMS"), "w", encoding="utf-8") as file:
    for name in sorted(files):
        file.write(f"{files[name]}  {name}\n")
print(f"   {len(files)} files")
PY
chmod 644 "$STAGE/manifest.json" "$STAGE/SHA256SUMS"

log "6. Self-test: this bundle's rattle-litewait doctor"
(cd "$WORK" && env -u RATTLE_LITEWAIT_HOME "$STAGE/bin/rattle-litewait" doctor) || die "the bundle doesn't work, so it was not packed"

# ---------------------------------------------------------------- pack
log "7. Packing"
pack() { tar --sort=name --format=gnu --mtime=@0 --owner=0 --group=0 --numeric-owner --mode=u=rwX,go=rX,a-st -C "$OUT" -cf - "$NAME"; }
results=("$NAME.tar.gz")
pack | gzip -n > "$OUT/$NAME.tar.gz"
if command -v zstd >/dev/null; then
  pack | zstd -q -15 -T1 -f -o "$OUT/$NAME.tar.zst"; results+=("$NAME.tar.zst")
else echo "   no zstd here, so no .tar.zst"; fi
for file in "${results[@]}"; do (cd "$OUT" && sha256sum "$file" | tee "$file.sha256"); done
echo "   unpacked: $(du -sm --apparent-size "$STAGE" | cut -f1) MB. packed:$(cd "$OUT" && du -m --apparent-size "${results[@]}" | awk '{printf " %s %s MB", $2, $1}')"
echo "Done. Publish these with their .sha256 files."

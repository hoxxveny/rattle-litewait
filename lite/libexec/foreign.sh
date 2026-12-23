# shellcheck shell=bash
# foreign.sh: lets a Rattle program call C with no Bazel. Source it from bash; it defines `foreign_image`.
#
# Everything here is UNPROVED. Rattle checks no C code, and it can't check that an `extern "C"` declaration
# matches the C function that it names. A wrong one compiles, links, and then corrupts memory.
#
# `rattle build` can't do this, since it takes no `--image`. So a caller runs the single steps, in this order,
# inside the project folder (the one with src/ and c/). These are the steps that upstream's bazel/rules.bzl runs
# for a dev build. Here L is the bundle's lib folder, and O is a folder for the outputs:
#
#   ALL="--threads 2 --library-crates core,os,access,heap,global,alloc,std"
#
#   1. For each local library crate, those that it uses first. Here `util` is one that uses core and std:
#        FACES="--interface $L/core.rti --codegen-interface $L/core.rtc
#               --interface $L/std.rti  --codegen-interface $L/std.rtc"
#        rattle interface $ALL --crate-name util $FACES --output $O/util.rti --codegen-output $O/util.rtc util/src/lib.rt
#        rattle bodies    $ALL --crate-name util $FACES --output $O/util.rtb --export-output $O/util.rtg util/src/lib.rt
#        rattle object    $ALL --crate-name util --output $O/util.rts $O/util.rtb $L/{core,os,access,heap,global,alloc,std}.rtg
#
#   2. For the main crate `app`, the same without the `interface` step. FACES also needs util's .rti and .rtc:
#        rattle bodies    $ALL --crate-name app $FACES --output $O/app.rtb --export-output $O/app.rtg src/main.rt
#        rattle object    $ALL --crate-name app --output $O/app.rts $O/app.rtb \
#                         $L/{core,os,access,heap,global,alloc,std}.rtg $O/util.rtg
#
#   3. The image, and the executable. Both take the same objects, with the main crate's last:
#        OBJECTS=($L/{core,os,access,heap,global,alloc,std}.rts $O/util.rts $O/app.rts)
#        RATTLE=path/to/rattle FOREIGN_CRATE=app foreign_image $O/app.image $O/foreign -- "${OBJECTS[@]}"
#        rattle link --unproved $ALL --crate-name app --image $O/app.image --output $O/app "${OBJECTS[@]}"
#
# FACES names only the crates that a crate uses directly. `object` takes the .rtg of every crate below, even
# indirectly. Run step 3 again after any change in src/ or c/. C runs on Rattle's stacks and can count on 100 KiB;
# `rattle link --foreign-stack BYTES` gives it more.
#
# foreign_image OUT_IMAGE WORKDIR -- OBJECT...
#   Compiles each c/*.c of the current folder with gcc, and links those, libc, libm and what c/link.txt lists with
#   the names that the objects import. It needs no c/ folder if the program calls only libc and libm.
#   Returns 1 after a message on stderr if anything fails, and then leaves no OUT_IMAGE.
#
#   RATTLE          the compiler (required)
#   FOREIGN_CRATE   the main crate's name (default: the last object's file name, without its extension)
#
#   c/link.txt (optional) has one linker word on each line: -lNAME, -LFOLDER, or the path of an .a or .o file. Paths
#   start from the project folder. Blank lines and lines that start with # are skipped. Nothing else is allowed.

_foreign_say() { printf 'foreign: %s\n' "$*" >&2; }

# Puts the words of the file $1 in the array _foreign_words, or explains the first bad line.
_foreign_read_words() {
  local file=$1 line number=0
  _foreign_words=()
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    line=${line%$'\r'}
    line=${line#"${line%%[![:space:]]*}"}
    line=${line%"${line##*[![:space:]]}"}
    case $line in
      "" | "#"*) continue ;;
      *[[:space:]]*)
        _foreign_say "$file line $number: \"$line\" has a space. Put one word on each line."
        return 1 ;;
      -l?* | -L?*) ;;
      -* | @*)
        _foreign_say "$file line $number: \"$line\" isn't allowed. Use only -lNAME, -LFOLDER, or a path to an .a or .o file."
        return 1 ;;
      *.a | *.o)
        if [ ! -f "$line" ]; then
          _foreign_say "$file line $number: there is no file $line (paths start from the project folder)"
          return 1
        fi ;;
      *)
        _foreign_say "$file line $number: \"$line\" isn't allowed. Use only -lNAME, -LFOLDER, or a path to an .a or .o file."
        return 1 ;;
    esac
    _foreign_words+=("$line")
  done < "$file"
}

foreign_image() {
  if [ $# -lt 4 ] || [ "$3" != -- ]; then
    _foreign_say "usage: foreign_image OUT_IMAGE WORKDIR -- OBJECT..."
    return 1
  fi
  local image=$1 work=$2
  shift 3
  local last=${!#}
  local crate=${FOREIGN_CRATE:-$(basename "${last%.*}")}
  local source object missing name
  local -a objects=() _foreign_words=()

  # An image left from an earlier run must not pass for this one's.
  rm -f "$image" || return 1

  if [ -z "${RATTLE:-}" ]; then
    _foreign_say "set RATTLE to the path of the compiler"
    return 1
  fi
  if ! command -v gcc >/dev/null 2>&1; then
    _foreign_say "this program calls C, which needs gcc, and gcc isn't installed."
    _foreign_say "Ubuntu, Debian or WSL: sudo apt install gcc libc6-dev    Fedora: sudo dnf install gcc glibc-devel"
    return 1
  fi
  if [ -f c/link.txt ]; then _foreign_read_words c/link.txt || return 1; fi
  mkdir -p "$work" || return 1

  for source in c/*.c; do
    [ -f "$source" ] || continue
    object=$work/$(basename "$source" .c).c.o
    if ! gcc -O2 -Wall -c "$source" -o "$object"; then
      _foreign_say "$source doesn't compile; gcc's messages are above"
      return 1
    fi
    objects+=("$object")
  done

  if ! "$RATTLE" imports --crate-name "$crate" --output "$work/imports.o" "$@"; then
    _foreign_say "the compiler couldn't list the foreign functions"
    return 1
  fi

  # The imports have `main`, so they go first. Libraries go after what uses them.
  if ! LC_ALL=C gcc "$work/imports.o" "${objects[@]}" "${_foreign_words[@]}" -lm -pthread -o "$image" 2> "$work/link.log"; then
    cat "$work/link.log" >&2
    rm -f "$image"
    missing=$(sed -n "s/.*undefined reference to [\`']\([^']*\)'.*/\1/p" "$work/link.log" | sort -u)
    for name in $missing; do
      _foreign_say "nothing defines the C function or variable \"$name\". Define it in c/*.c, or name its library in c/link.txt."
    done
    if grep -q 'multiple definition of .main' "$work/link.log"; then
      _foreign_say "the C code has a main, but the Rattle program's main starts this program. Remove the one in C, or check that FOREIGN_CRATE ($crate) is the main crate."
    fi
    [ -n "$missing" ] || _foreign_say "the C code didn't link; the linker's messages are above"
    return 1
  fi
  cat "$work/link.log" >&2
}

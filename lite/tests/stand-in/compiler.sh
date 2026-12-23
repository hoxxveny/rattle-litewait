#!/usr/bin/env bash
# A stand-in for Rattle's compiler, for tests of the tools around it. It is NOT a compiler: it accepts any file
# that contains "fn ", and its "programs" print the string in the source's `let text = "…";` line. Its "proofs" are
# empty words: a theorem "fails" if one of its .antt files contains FALSE.
# A test in a source passes if its name starts with `good`, and any other panics.
# make-stand-in.sh wraps it in a tiny ELF executable, as the real compiler is one.
[ -n "${STANDIN_LOG:-}" ] && echo "$*" >> "$STANDIN_LOG"
step=$1; out="" codegen="" export_to="" io="" axiom="" crate="" prev="" src="" antt=()
for a in "$@"; do
  case $prev in
    --output) out=$a ;; --codegen-output) codegen=$a ;; --export-output) export_to=$a ;; --if-io-tests) io=1 ;;
    --axiom) axiom=$a ;; --crate-name) crate=$a ;; --antt | --spec) antt+=("${a#*=}") ;;
  esac
  case $a in *.rt) src=$a ;; *=*.rt,*) src=${a#*=}; src=${src%%,*} ;; esac
  prev=$a
done
last=${*: -1}
text_of() { grep -o 'let text = "[^"]*"' "$1" | head -1 | sed 's/^let text = "//; s/"$//'; }
program() { printf '#!/bin/sh\nprintf "%%b" "%s"\n' "$(text_of "$1")" > "$out"; chmod +x "$out"; }
if [ -n "$src" ] && ! grep -q 'fn ' "$src"; then echo "error: $src: expected an item" >&2; exit 1; fi
if [ -n "$io" ]; then : > "$out"; exit 0; fi
case $step in
  build)     program "$src" ;;
  mir)       echo "$PWD/$src" > "$out" ;;
  interpret) printf '%b' "$(text_of "$(cat "$last")")"; echo "${STANDIN_OUTCOME:-returned 0}" > "$out" ;;
  expand)    echo "expanded" > "$out" ;;
  interface) echo interface > "$out"; echo layouts > "$codegen" ;;
  bodies)    case $src in /*) ;; *) src=$PWD/$src ;; esac; echo "$src" > "$out"; echo export > "$export_to" ;;
  object)    for a in "$@"; do case $a in *.rtb) cp "$a" "$out"; break ;; esac; done ;;
  link)      source_file=$(cat "$last")
             # A harness ends as the id that it gets says: 32 is 50 in hexadecimal, and 84 is 132.
             case $source_file in
               */harness/*) printf '#!/bin/sh\ncase $1 in *84) echo "panicked: a message" >&2; kill -ILL $$ ;; esac\nexit $((0x$1))\n' > "$out"
                            chmod +x "$out" ;;
               *) program "$source_file" ;;
             esac ;;
  test-list) list=$(awk -v crate="$crate" '
               /#\[should_panic\]/ { panics = " panics" } /#\[ignore\]/ { ignored = " ignored" } /#\[test\]/ { test = 1 }
               test && match($0, /fn [a-z_]+/) { name = substr($0, RSTART + 3, RLENGTH - 3)
                 print (name ~ /^good/ ? "32" : "84"), crate "::" name panics ignored; test = 0; panics = ignored = "" }' "$src")
             [ -n "$list" ] || { echo "error: \`$crate\` has no tests" >&2; exit 1; }
             echo "$list" > "$out" ;;
  contracts | theorem | typing | verdict)
             [ ! -e "$out.cache" ] || { echo "error: $out.cache was there before the step" >&2; exit 9; }
             mkdir "$out.cache"
             for a in "${antt[@]}"; do
               if grep -q FALSE "$a"; then echo "error: $a: this goal isn't proved" >&2; exit 1; fi
             done
             if [ "$step" = verdict ]; then
               [ -z "${STANDIN_NO_VERDICT:-}" ] || { echo "error: no verdict" >&2; exit 1; }
               printf '#!/bin/sh\necho proved\n' > "$out"
               [ -z "$axiom" ] || echo "axiom $axiom" > "$out.axioms"
             else
               echo "$step" > "$out"
             fi
             [ "$step" != contracts ] || for x in below layouts records; do echo $x > "$out.$x"; done ;;
esac

#!/usr/bin/env bash
# The body of ../../action.yml: installs a Rattle Litewait bundle, then proves each project. It fails if any proof does.
#   RL_BUNDLE    a bundle with proofs: an https link, or a file
#   RL_SHA256    its SHA-256. Required, since the job trusts what is in the bundle
#   RL_PROJECTS  folders that have src/, one on each line
#   RL_COMMANDS  what to run in each, such as "check test verify"
# On GitHub it also writes a summary, and marks failed goals on the changed lines.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
die() { echo "::error::$*"; exit 1; }
[ -n "${RL_BUNDLE:-}" ] || die "set 'bundle' to a Rattle Litewait bundle with proofs"
[[ ${RL_SHA256:-} =~ ^[0-9a-f]{64}$ ]] || die "set 'sha256' to the bundle's SHA-256, 64 lowercase hex digits"
dir=${RL_DIR:-$HOME/.rattle-litewait-ci/$RL_SHA256}
summary=${GITHUB_STEP_SUMMARY:-/dev/null}

if [ ! -x "$dir/bin/rattle-litewait" ]; then
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  case $RL_BUNDLE in
    https://*) file=$work/$(basename "${RL_BUNDLE%%\?*}"); curl -fsSL --proto '=https' --retry 3 -o "$file" "$RL_BUNDLE" ;;
    *://*) die "'bundle' has to be an https link" ;;
    *) file=$RL_BUNDLE; [ -f "$file" ] || die "there is no file $file" ;;
  esac
  have=$(sha256sum "$file" | cut -d' ' -f1)
  [ "$have" = "$RL_SHA256" ] || die "the bundle's SHA-256 is $have, and not the one given"
  bash "$here/../../skill/rattle-litewait/scripts/install.sh" "$file" --dir "$dir"
fi
export PATH="$dir/bin:$PATH" NO_COLOR=1
unset RATTLE_LITEWAIT_HOME

# A % or a line break would end a GitHub message early.
escape() { local text=${1//'%'/%25}; text=${text//$'\r'/}; printf '%s' "${text//$'\n'/%0A}"; }

# Turns "error: MESSAGE" and the " --> FILE:LINE:COLUMN" after it into a mark on that line.
annotate() {
  local project=$1 line message="" file row column
  while IFS= read -r line; do
    case $line in
      error:*) message=${line#error: } ;;
      *"--> "*)
        [ -n "$message" ] || continue
        IFS=: read -r file row column <<< "${line#*--> }"
        file=${file#"$PWD/"}
        [ "$project" = . ] || file=$project/$file
        echo "::error file=$file,line=${row:-1},col=${column:-1}::$(escape "$message")"
        message="" ;;
    esac
  done
}

echo "### Rattle proofs" >> "$summary"
status=0 count=0
while IFS= read -r project; do
  project=${project%/}
  [ -n "$project" ] || continue
  count=$((count + 1))
  [ -d "$project/src" ] || { echo "::error::$project has no src/ folder"; status=1; continue; }
  for command in ${RL_COMMANDS:-verify}; do
    case $command in check | test | verify) ;; *) die "'commands' can have check, test and verify, and not '$command'" ;; esac
    echo "::group::$project: rattle-litewait $command"
    code=0
    out=$(cd "$project" && rattle-litewait "$command" 2>&1 < /dev/null) || code=$?
    printf '%s\n' "$out"
    echo "::endgroup::"
    if [ $code = 0 ]; then
      echo "- ✅ \`$project\`: $command" >> "$summary"
    else
      status=1
      annotate "$project" <<< "$out"
      { echo "- ❌ \`$project\`: $command"; echo; printf '%s\n' "$out" | head -60 | sed 's/^/      /'; echo; } >> "$summary"
    fi
  done
done <<< "${RL_PROJECTS:-.}"
[ $count -gt 0 ] || die "'projects' names no folder"
if [ $status = 0 ]; then echo "Every project passed."; else echo "::error::Rattle Litewait: at least one project failed"; fi
exit $status

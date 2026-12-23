---
name: setup
description: Installs Rattle Litewait on this PC, so that Claude can write, run and prove Rattle code. Use when the user asks to set up, install, update, repair or remove Rattle or Rattle Litewait, or when a rattle command or the rattle MCP server says that it isn't installed.
---

# Set up Rattle Litewait

Do the work for the user, and explain it in plain words. Many people who ask for this are new to Linux. Rattle Litewait is an unofficial community
project that packages Anthropic's Rattle compiler.

1. **Look first.** Run `bash "${CLAUDE_PLUGIN_ROOT}/rattle-litewait/scripts/setup.sh" check`. It changes nothing.
   - Not Linux, or no AVX2: stop and explain. On Windows, Claude Code has to run inside WSL2: the user runs `wsl --install -d Ubuntu` in PowerShell as
     administrator, restarts, installs Claude Code in Ubuntu, and adds this plugin there. No AVX2 can't be fixed.
   - Already installed: say so, and ask if they want to update it or to add the proofs.
2. **Ask before you download.** Say what will happen: one download from the project's GitHub releases, checked against a pinned SHA-256, unpacked into
   `~/.rattle-litewait`, and nothing outside their home folder. Then let them choose:
   - **With proofs** (about 358 MB to download, 3 GB on disk): everything, and proving code is the point of Rattle. Recommend this one if they have 4 GB free.
   - **Small** (about 60 MB, under 1 GB on disk): writes, runs and tests Rattle, and can't prove anything.
3. **Install.** Run `bash "${CLAUDE_PLUGIN_ROOT}/rattle-litewait/scripts/setup.sh" proofs` (or `lite`). The big one can take several minutes, so give it time.
   It ends with `doctor`, whose lines should all be `[ok]` (a `[warn]` is advice).
   - If a checksum doesn't match, stop. Never install that file, and never skip the check.
   - If a tool is missing, show the `sudo apt install …` line and let the user run it, as it needs their password.
   - If it says that there is no download address yet, tell the user, and ask for a bundle's file. Never look for one elsewhere.
4. **PATH.** Ask, then run `bash "${CLAUDE_PLUGIN_ROOT}/rattle-litewait/scripts/install.sh" --path-only`.
5. **Show that it works.** In a new folder that the user agrees to, run `rattle-litewait new hello`, then in it `rattle-litewait run`, and with proofs
   `rattle-litewait verify`. Use `~/.rattle-litewait/bin/rattle-litewait` if PATH isn't updated yet. Show the real output.
6. **Connect.** Tell the user to run `/reload-plugins`, so that the plugin's proof checker connects. Then suggest a first thing to ask, such as "write a function in
   Rattle that averages two sensor readings, and prove it".

To remove it: ask, then delete `~/.rattle-litewait` and `~/.rattle-litewait.old`, and the two lines after `# Rattle Litewait` in `~/.bashrc`.
Report only what the commands printed. If a step fails, show its message. `../rattle-litewait/references/troubleshooting.md` covers the usual ones.

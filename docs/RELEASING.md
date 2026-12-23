# Releasing

1. Build the bundles ([how](BUILDING.md)), and write each one's SHA-256 in `skill/rattle-litewait/release.json`. The plugin installs only those files.
2. Commit, push, then publish a release with the new tag `v0.2.0` on GitHub's Releases page. A workflow adds the skill, the VS Code extension, and the
   bundles if they are on the branch `bundle-parts`, as `lite/part-00` and on and `proofs/part-00` and on (`split -b 45M -d`).
3. Otherwise add the two bundles and their `.sha256` files to that release. **Don't rename them:** the plugin downloads them by name.
4. In Claude Code, on a PC that has never had Rattle Litewait, run the two lines of the README under "Get it".
5. Run the "Windows (WSL2)" workflow from the Actions tab.

If you fork this, replace `hoxxveny` with your own username in the files that `grep -rl hoxxveny .` lists.

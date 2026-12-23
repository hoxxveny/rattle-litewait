# SPDX-License-Identifier: Apache-2.0

"""Finds the Rattle Litewait bundle and gcc.

In MODULE.bazel, a root module can say where the bundle is:

    rattle_litewait = use_extension("@rattle_litewait//:extensions.bzl", "rattle_litewait")
    rattle_litewait.bundle(path = "/opt/rattle-litewait")                      # an unpacked one, or
    rattle_litewait.bundle(url = "https://..", sha256 = "..", strip_prefix = "rattle-litewait-..")

With no tag, it is the folder in the environment variable RATTLE_LITEWAIT_HOME, or else ~/.rattle-litewait.
"""

_LIBRARY = ["core", "os", "access", "heap", "global", "alloc", "std"]
_EXTENSIONS = ["rti", "rtc", "rtg", "rts"]

_BUILD = """\
load("@rattle_litewait//:defs.bzl", "rattle_litewait_bundle")

rattle_litewait_bundle(
    name = "bundle",
    compiler = "bin/rattle",
    gcc = {gcc},
    gcc_path = {gcc_path},
    gcc_version = {gcc_version},
    library = {library},
    visibility = ["//visibility:public"],
)
"""

def _find_gcc(rctx):
    """Returns gcc's path and version, or two empty strings, as a program without C doesn't need it."""
    gcc = rctx.which(rctx.attr.gcc) if "/" not in rctx.attr.gcc else rctx.path(rctx.attr.gcc)
    if not gcc or not gcc.exists:
        return "", ""

    # Bazel makes this repository again after an update of gcc, and the version is part of each C action's key.
    rctx.watch(gcc)
    result = rctx.execute([gcc, "--version"], environment = {"LC_ALL": "C"})
    if result.return_code:
        fail("%s --version failed: %s" % (gcc, result.stderr))
    return str(gcc), result.stdout.split("\n")[0]

def _bundle_repository_impl(rctx):
    if rctx.os.name != "linux" or rctx.os.arch not in ["amd64", "x86_64"]:
        fail("the Rattle Litewait bundle runs only on x86-64 Linux (or WSL2), and this is %s on %s" % (rctx.os.name, rctx.os.arch))

    files = ["bin/rattle"] + ["lib/%s.%s" % (crate, it) for crate in _LIBRARY for it in _EXTENSIONS]
    if rctx.attr.url:
        rctx.download_and_extract(url = rctx.attr.url, sha256 = rctx.attr.sha256, stripPrefix = rctx.attr.strip_prefix)
        for file in files:
            if not rctx.path(file).exists:
                fail("%s has no %s. Check `strip_prefix`." % (rctx.attr.url, file))
    else:
        home = rctx.getenv("HOME", "")
        folder = rctx.attr.path or rctx.getenv("RATTLE_LITEWAIT_HOME") or home + "/.rattle-litewait"
        if not folder.startswith("/"):
            fail("the bundle's path has to be absolute, and it is `%s`" % folder)
        for file in files:
            target = rctx.path(folder + "/" + file)
            if not target.exists:
                fail("there is no Rattle Litewait bundle at %s: it has no %s. Unpack one there, set RATTLE_LITEWAIT_HOME, or use the `bundle` tag, as docs/BAZEL.md says." % (folder, file))

            # So that a newer bundle in the same folder is noticed.
            rctx.watch(target)
            rctx.symlink(target, file)

    gcc_path, gcc_version = _find_gcc(rctx)
    rctx.file("BUILD.bazel", _BUILD.format(
        gcc = repr(rctx.attr.gcc),
        gcc_path = repr(gcc_path),
        gcc_version = repr(gcc_version),
        library = repr(files[1:]),
    ), executable = False)

_bundle_repository = repository_rule(
    implementation = _bundle_repository_impl,
    attrs = {
        "gcc": attr.string(default = "gcc"),
        "path": attr.string(),
        "sha256": attr.string(),
        "strip_prefix": attr.string(),
        "url": attr.string(),
    },
)

_bundle_tag = tag_class(
    doc = "Where the bundle is. Only the root module's counts.",
    attrs = {
        "gcc": attr.string(doc = "The name of gcc on PATH, or its absolute path.", default = "gcc"),
        "path": attr.string(doc = "The absolute path of an unpacked bundle."),
        "sha256": attr.string(doc = "The SHA-256 of the file at `url`. It is required with that."),
        "strip_prefix": attr.string(doc = "The folder inside that file that has bin/ and lib/."),
        "url": attr.string(doc = "A bundle's .tar.gz."),
    },
)

def _rattle_litewait_impl(mctx):
    tags = [tag for module in mctx.modules if module.is_root for tag in module.tags.bundle]
    if len(tags) > 1:
        fail("MODULE.bazel has %d `rattle_litewait.bundle` tags, and there can be only one" % len(tags))
    if not tags:
        _bundle_repository(name = "rattle_litewait_bundle")
        return

    tag = tags[0]
    if tag.path and tag.url:
        fail("`rattle_litewait.bundle` takes either `path` or `url`")
    if tag.url and not tag.sha256:
        fail("`rattle_litewait.bundle` needs `sha256` with `url`, as the bundle has a program that every build runs")
    if tag.sha256 and not tag.url or tag.strip_prefix and not tag.url:
        fail("`sha256` and `strip_prefix` are only for a `url`")
    _bundle_repository(
        name = "rattle_litewait_bundle",
        gcc = tag.gcc,
        path = tag.path,
        sha256 = tag.sha256,
        strip_prefix = tag.strip_prefix,
        url = tag.url,
    )

rattle_litewait = module_extension(implementation = _rattle_litewait_impl, tag_classes = {"bundle": _bundle_tag})

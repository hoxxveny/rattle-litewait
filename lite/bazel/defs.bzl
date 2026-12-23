# SPDX-License-Identifier: Apache-2.0

"""Builds Rattle crates, and the C that they call, with the prebuilt compiler of a Rattle Litewait bundle.

NOTHING HERE IS PROVED. These rules run no proof step, so an executable's file is always NAME.unproved. Rattle also
checks no C, and can't check that an `extern "C"` declaration matches the C function that it names. For proofs, use
upstream's own rules.

The steps are those that upstream's bazel/rules.bzl runs for an unproved dev build, and that ../libexec/foreign.sh
describes. The difference is that gcc links the C here, where upstream uses rustc.

A crate is identified by its name alone, so two crates in one program can't share one.
"""

# With dependencies first, which is the order that `link` takes.
_LIBRARY = ["core", "os", "access", "heap", "global", "alloc", "std"]

# What a crate can name with no `deps`.
_NAMED = ["core", "std"]

_BundleInfo = provider(
    doc = "The bundle, and the gcc that links C.",
    fields = {
        "compiler": "The compiler's File.",
        "gcc": "What the bundle tag calls gcc.",
        "gcc_path": "gcc's absolute path, or an empty string if there is none.",
        "gcc_version": "The first line of `gcc --version`.",
        "library": "A dict from `core.rti` and so on to the File.",
    },
)

RattleLitewaitInfo = provider(
    doc = "A compiled crate. The depsets have dependencies first, and leave out the standard library.",
    fields = {
        "codegen_interface": "The File of its layouts and inline functions.",
        "exports": "A depset of the Files of its generic and inline bodies, and those of the crates below it.",
        "foreign": "Whether it or a crate below it calls C.",
        "foreign_files": "A depset of the .o and .a Files of its C, and that of the crates below it, with dependents first.",
        "foreign_words": "A depset of the -l words for its C, and those of the crates below it.",
        "interface": "The File of its signatures and types.",
        "names": "A depset of (crate name, label) for it and the crates below it.",
        "objects": "A depset of the Files of its machine code, and that of the crates below it.",
    },
)

def _bundle_impl(ctx):
    return [_BundleInfo(
        compiler = ctx.file.compiler,
        gcc = ctx.attr.gcc,
        gcc_path = ctx.attr.gcc_path,
        gcc_version = ctx.attr.gcc_version,
        library = {file.basename: file for file in ctx.files.library},
    )]

rattle_litewait_bundle = rule(
    doc = "Only the bundle's repository uses this.",
    implementation = _bundle_impl,
    attrs = {
        "compiler": attr.label(allow_single_file = True, mandatory = True),
        "gcc": attr.string(),
        "gcc_path": attr.string(),
        "gcc_version": attr.string(),
        "library": attr.label_list(allow_files = True),
    },
)

def _bundle(ctx):
    return ctx.attr._bundle[_BundleInfo]

def _library(ctx, extension):
    files = _bundle(ctx).library
    return [files["%s.%s" % (crate, extension)] for crate in _LIBRARY]

def _crate_name(ctx):
    name = ctx.attr.crate_name or ctx.label.name
    if not name.replace("_", "a").isalnum() or name[0].isdigit():
        fail("a crate's name can have only letters, digits and _, so give `%s` a `crate_name`" % name)
    if name in _LIBRARY:
        fail("`%s` is a crate of the standard library, so this one needs another `crate_name`" % name)
    return name

def _declare(ctx, extension):
    # In a folder of its own, so that a target `x` never clashes with a file x/...
    return ctx.actions.declare_file("%s.crate/%s.%s" % (ctx.label.name, _crate_name(ctx), extension))

def _run_step(ctx, step, output, arguments, inputs, other_outputs = []):
    common = ctx.actions.args()
    common.add(step)
    common.add("--threads", ctx.attr.threads)
    common.add("--library-crates", ",".join(_LIBRARY))
    common.add("--crate-name", _crate_name(ctx))
    common.add("--output", output)
    ctx.actions.run(
        executable = _bundle(ctx).compiler,
        arguments = [common, arguments],
        env = {},
        execution_requirements = {"cpu:%d" % ctx.attr.threads: ""},
        inputs = inputs,
        mnemonic = "RattleLitewait" + step.title(),
        outputs = [output] + other_outputs,
        progress_message = "Running Rattle's %s step of %%{label} (unproved)" % step,
    )

def _run_gcc(ctx, output, arguments, inputs, mnemonic, message):
    bundle = _bundle(ctx)
    if not bundle.gcc_path:
        fail("%s calls C, which needs gcc, and there is no `%s`. Ubuntu, Debian or WSL: sudo apt install gcc libc6-dev" % (ctx.label, bundle.gcc))
    ctx.actions.run(
        executable = bundle.gcc_path,
        arguments = [arguments],
        env = {
            "LC_ALL": "C",
            "PATH": "/usr/bin:/bin",  # where gcc finds as and ld
            "RATTLE_LITEWAIT_GCC": bundle.gcc_version,  # so that another version doesn't reuse this one's outputs
        },
        inputs = inputs,
        mnemonic = mnemonic,
        outputs = [output],
        progress_message = message,
    )

def _compile_c(ctx):
    objects = []
    for source in ctx.files.c_srcs:
        if source.extension != "c":
            continue

        # The whole path, as two folders can each have a util.c.
        place = source.short_path.removeprefix("../").removesuffix(".c")
        output = ctx.actions.declare_file("%s.crate/c/%s.o" % (ctx.label.name, place))
        arguments = ctx.actions.args()
        arguments.add_all(["-O2", "-Wall", "-c"])
        arguments.add_all(ctx.attr.copts)
        arguments.add(source)
        arguments.add("-o", output)
        _run_gcc(ctx, output, arguments, ctx.files.c_srcs, "RattleLitewaitCc", "Compiling %{input} for %{label}")
        objects.append(output)
    return objects

def _check_linkopts(ctx):
    for word in ctx.attr.linkopts:
        if not word.startswith("-l") or len(word) == 2 or " " in word:
            fail("`linkopts` can have only words like -lz, and this has `%s`. Put an .a or .o file in `c_deps`." % word)

def _compile(ctx, is_library):
    """Runs the steps for one crate, and returns its RattleLitewaitInfo."""
    _check_linkopts(ctx)
    deps = [dep[RattleLitewaitInfo] for dep in ctx.attr.deps]
    library = _bundle(ctx).library

    names = depset([(_crate_name(ctx), str(ctx.label))], transitive = [dep.names for dep in deps])
    labels = {}
    for name, label in names.to_list():
        if labels.setdefault(name, label) != label:
            fail("%s and %s are both crates named `%s`, so give one another `crate_name`" % (labels[name], label, name))

    interfaces = [library[name + ".rti"] for name in _NAMED] + [dep.interface for dep in deps]
    layouts = [library[name + ".rtc"] for name in _NAMED] + [dep.codegen_interface for dep in deps]

    def from_source(step, output, option, other_output):
        arguments = ctx.actions.args()
        arguments.add_all(interfaces, before_each = "--interface")
        arguments.add_all(layouts, before_each = "--codegen-interface")
        arguments.add(option, other_output)
        arguments.add(ctx.file.root)
        _run_step(ctx, step, output, arguments, depset([ctx.file.root] + ctx.files.srcs + interfaces + layouts), [other_output])

    interface, layout = None, None
    if is_library:
        interface, layout = _declare(ctx, "rti"), _declare(ctx, "rtc")
        from_source("interface", interface, "--codegen-output", layout)

    bodies, export = _declare(ctx, "rtb"), _declare(ctx, "rtg")
    from_source("bodies", bodies, "--export-output", export)

    exports_below = depset(transitive = [dep.exports for dep in deps], order = "postorder")
    all_exports = depset(_library(ctx, "rtg"), transitive = [exports_below])
    machine_code = _declare(ctx, "rts")
    arguments = ctx.actions.args()
    arguments.add(bodies)
    arguments.add_all(_library(ctx, "rtg"))
    arguments.add_all(exports_below)
    _run_step(ctx, "object", machine_code, arguments, depset([bodies], transitive = [all_exports]))

    # A cc_library also gives a .so, which an unproved program here has no use for.
    prebuilt = [file for file in ctx.files.c_deps if file.extension in ["a", "o"]]
    own_files = _compile_c(ctx) + prebuilt
    return RattleLitewaitInfo(
        codegen_interface = layout,
        exports = depset([export], transitive = [exports_below], order = "postorder"),
        foreign = bool(ctx.attr.calls_c or own_files or ctx.attr.linkopts) or any([dep.foreign for dep in deps]),
        foreign_files = depset(own_files, transitive = [dep.foreign_files for dep in deps], order = "topological"),
        foreign_words = depset(ctx.attr.linkopts, transitive = [dep.foreign_words for dep in deps], order = "topological"),
        interface = interface,
        names = names,
        objects = depset([machine_code], transitive = [dep.objects for dep in deps], order = "postorder"),
    )

def _library_impl(ctx):
    crate = _compile(ctx, is_library = True)
    files = depset([crate.interface, crate.codegen_interface], transitive = [crate.exports, crate.objects])
    return [crate, DefaultInfo(files = files)]

def _link_image(ctx, crate, objects):
    """Links the C and libc with the names that the Rattle code imports. Returns the File."""
    imports = _declare(ctx, "imports.o")
    arguments = ctx.actions.args()
    arguments.add_all(objects)
    _run_step(ctx, "imports", imports, arguments, objects)

    # The imports have `main`, so they go first. Libraries go after what uses them, and archives may use each other.
    image = _declare(ctx, "image")
    arguments = ctx.actions.args()
    arguments.add(imports)
    arguments.add("-Wl,--start-group")
    arguments.add_all(crate.foreign_files)
    arguments.add("-Wl,--end-group")
    arguments.add_all(crate.foreign_words)
    arguments.add_all(["-lm", "-pthread", "-o"])
    arguments.add(image)
    _run_gcc(ctx, image, arguments, depset([imports], transitive = [crate.foreign_files]), "RattleLitewaitCLink", "Linking the C of %{label}")
    return image

def _binary_impl(ctx):
    crate = _compile(ctx, is_library = False)
    objects = depset(_library(ctx, "rts") + crate.objects.to_list())
    if ctx.attr.foreign_stack and not crate.foreign:
        fail("%s calls no C, so it has no use for `foreign_stack`" % ctx.label)

    # This name is a promise to whoever finds the file: it says that nobody proved it.
    executable = ctx.actions.declare_file(ctx.label.name + ".unproved")
    arguments = ctx.actions.args()
    arguments.add("--unproved")
    inputs = objects
    if crate.foreign:
        image = _link_image(ctx, crate, objects)
        arguments.add("--image", image)
        inputs = depset([image], transitive = [objects])
    if ctx.attr.foreign_stack:
        arguments.add("--foreign-stack", ctx.attr.foreign_stack)
    arguments.add_all(objects)
    _run_step(ctx, "link", executable, arguments, inputs)
    return [DefaultInfo(executable = executable, files = depset([executable]))]

_ATTRIBUTES = {
    "c_deps": attr.label_list(doc = "Prebuilt C: .a or .o files, or targets that make them.", allow_files = [".a", ".o", ".so"]),
    "c_srcs": attr.label_list(doc = "C to compile with this crate: .c files, and the .h files that they include.", allow_files = [".c", ".h"]),
    "calls_c": attr.bool(doc = "Set it for a crate that calls only libc or libm. With `c_srcs`, `c_deps` or `linkopts`, it isn't needed."),
    "copts": attr.string_list(doc = "More options for `gcc -O2 -Wall -c`."),
    "crate_name": attr.string(doc = "The name that other crates use. The default is the target's."),
    "deps": attr.label_list(doc = "The `rattle_litewait_library` targets that it names.", providers = [RattleLitewaitInfo]),
    "linkopts": attr.string_list(doc = "Installed C libraries, as in `-lz`."),
    "root": attr.label(doc = "The file of its root module.", allow_single_file = [".rs", ".rt"], mandatory = True),
    "srcs": attr.label_list(doc = "All its source files, and those that they include.", allow_files = True),
    "threads": attr.int(doc = "Threads for each of the compiler's steps.", default = 1),
    "_bundle": attr.label(default = "@rattle_litewait_bundle//:bundle", providers = [_BundleInfo]),
}

_rattle_litewait_library = rule(implementation = _library_impl, attrs = _ATTRIBUTES)

_rattle_litewait_binary = rule(
    implementation = _binary_impl,
    attrs = _ATTRIBUTES | {
        "foreign_stack": attr.string(doc = "The bytes of stack that C can count on. The compiler's default is 100 KiB."),
    },
    executable = True,
)

def _root(srcs, stem, root):
    if root:
        return root
    found = [it for it in srcs or [] if type(it) == "string" and it.split(":")[-1] in [stem + ".rt", stem + ".rs"]]
    if len(found) != 1:
        fail("`srcs` needs exactly one of %s.rt and %s.rs, or set `root`" % (stem, stem))
    return found[0]

def _sources(srcs):
    return native.glob(["src/**"], allow_empty = True) if srcs == None else srcs

def rattle_litewait_library(name, srcs = None, root = None, **kwargs):
    """A crate that other crates can name in `deps`. It is UNPROVED.

    Args:
      name: the crate's name too, unless `crate_name` gives another.
      srcs: its source files. The default is all of src/.
      root: the file of its root module. The default is src/lib.rt or src/lib.rs.
      **kwargs: `c_srcs`, `c_deps`, `calls_c`, `linkopts`, `copts`, `deps`, `crate_name`, `threads`, and Bazel's own.
    """
    srcs = _sources(srcs)
    _rattle_litewait_library(name = name, srcs = srcs, root = _root(srcs, "src/lib", root), **kwargs)

def rattle_litewait_binary(name, srcs = None, root = None, foreign_stack = 0, **kwargs):
    """A Linux executable, which is UNPROVED. Its file is bazel-bin/PACKAGE/NAME.unproved, and `bazel run` works.

    Args:
      name: the crate's name too, unless `crate_name` gives another.
      srcs: its source files. The default is all of src/.
      root: the file of its root module. The default is src/main.rt or src/main.rs.
      foreign_stack: how many bytes of stack its C can count on. 0 means the compiler's default.
      **kwargs: as for `rattle_litewait_library`.
    """
    srcs = _sources(srcs)
    _rattle_litewait_binary(
        name = name,
        srcs = srcs,
        root = _root(srcs, "src/main", root),
        foreign_stack = str(foreign_stack) if foreign_stack else "",
        **kwargs
    )

"""rattle-litewait export: turns a proved Rattle library into packages for Python, Node.js, Java, Rust, Go and C.

docs/EXPORT.md says what it does and what the proof covers. commands/export starts it.
"""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True

import bind_c
import bind_go
import bind_java
import bind_node
import bind_python
import bind_rust
from model import Builder
from source import MARK, Crate, ExportError, foreign_words, read_text
from wrapper import ALLOCATOR, Wrapper

LANGUAGES = ("python", "node", "java", "rust", "go", "c")
STANDARD = ("core", "os", "access", "global", "alloc", "heap", "std")   # in link order
WORK = ".rattle-litewait/export.d"
VERSION = "0.1.0"
TOOL = "rattle-litewait export"

# What each of the standard library's crates uses, as in bin/rattle-litewait.
BELOW = {"core": (), "os": ("core",), "access": ("core", "os"), "global": ("core",), "alloc": ("core", "global"),
         "heap": ("core", "access", "os"), "std": ("core", "access", "alloc", "global", "heap", "os")}
# C's own headers. A crate of such a name would have a header that hides one of them.
C_HEADERS = set("""assert complex ctype errno fenv float inttypes iso646 limits locale math setjmp signal stdalign stdarg stdatomic stdbool
stddef stdint stdio stdlib stdnoreturn string tgmath threads time uchar wchar wctype unistd dlfcn pthread jni""".split())

COVERED = ("Rattle checked the source of the crate and of the C wrapper around it: every contract that is listed here, of the very functions "
           "that the library has, and that they have no undefined behaviour for any argument of their types. An empty program that has the "
           "whole library also got a verdict, which it can't if anything in it calls foreign code.")
UNCHECKED = ("Nothing. Nobody checked that the crate meets its contracts, and even safe code can corrupt memory. Rattle checked only that the "
             "exported functions ask nothing of their callers.")
LEFT_OUT = "left out, as its C wrapper couldn't be proved to meet it"
NOT_COVERED = [
    "the machine code: no theorem covers the compiler's output in a library",
    "the four lines that give the library the standard heap, which a program has by default",
    "the step that joins that code to a shared object, and the system's linker and C library",
    "the glue for Node.js and Java, and the package for each language",
    "that a caller in C passes pointers to memory of the length it says, and leaves it alone during the call",
    "running out of stack or memory, which ends the process",
]


def say(text):
    print(text, file=sys.stderr, flush=True)


class Project:
    """The crate in the current folder, as rattle-litewait sees it."""

    def __init__(self, environment):
        self.environment = environment
        if not os.path.isfile("src/lib.rt"):
            there = "It has a src/main.rt, so it is a program. " if os.path.isfile("src/main.rt") else ""
            raise ExportError(f"no src/lib.rt here. {there}Run this in a library's folder, or make one with: rattle-litewait new --lib NAME")
        if os.path.isfile("src/main.rt"):
            raise ExportError("this has both a src/main.rt and a src/lib.rt. Export the library from a folder of its own")
        self.crates_folder = "crates"
        if not os.path.isdir("crates") and os.path.basename(os.path.dirname(os.getcwd())) == "crates":
            self.crates_folder = ".."
        conf = read_conf("rattle-litewait.conf")
        name = environment.get("RL_CRATE") or (conf.get("name") or [""])[0] or os.path.basename(os.getcwd())
        name = re.sub(r"[^A-Za-z0-9_]", "_", name).lower()
        self.name = name if re.match(r"[a-z_]", name) else f"app_{name}"
        if self.name in STANDARD:
            raise ExportError(f"'{self.name}' is one of the standard library's crates, so call this one something else, with a line "
                              "'name NAME' in rattle-litewait.conf")
        self.folders, self.confs, self.order = {self.name: "."}, {self.name: conf}, []
        self.visit(self.name)

    def deps(self, crate):
        conf = self.confs[crate]
        return ["core", *([] if "no-std" in conf else ["std"]), *(it for it in conf.get("deps", []) if it not in ("core", "std"))]

    def visit(self, crate):
        for dep in self.deps(crate):
            if dep in STANDARD or dep in self.order:
                continue
            if dep not in self.folders:
                self.folders[dep] = os.path.join(self.crates_folder, dep)
                if not os.path.isfile(os.path.join(self.folders[dep], "src/lib.rt")):
                    raise ExportError(f"'{crate}' uses the crate '{dep}', and there is no {self.folders[dep]}/src/lib.rt")
                self.confs[dep] = read_conf(os.path.join(self.folders[dep], "rattle-litewait.conf"))
            self.visit(dep)
        if crate not in self.order:
            self.order.append(crate)


def read_conf(path):
    found = {}
    if os.path.isfile(path):
        for line in read_text(path).splitlines():
            words = line.split()
            if words and not words[0].startswith("#"):
                found.setdefault(words[0], []).extend(words[1:])
    return found


def copy_crate(folder, to):
    """Copies what a proof reads. The rest of the export uses only this copy, so nothing can change in between."""
    if os.path.isdir(os.path.join(folder, "c")):
        raise ExportError(f"{folder}/c has C code, which no proof covers, so this can't be exported")
    for name in ("src", "specs", "proofs", "lemmas"):
        if os.path.isdir(os.path.join(folder, name)):
            shutil.copytree(os.path.join(folder, name), os.path.join(to, name))
    conf = os.path.join(folder, "rattle-litewait.conf")
    if os.path.isfile(conf):
        # The copy's folder has the crate's name, which may come from somewhere else than this file.
        write(os.path.join(to, "rattle-litewait.conf"), "".join(
            line + "\n" for line in read_text(conf).splitlines() if line.split()[:1] != ["name"]))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        file.write(text)


def sha256(path):
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()


def shown_clauses(export):
    """The author's clauses that the proof of the C wrapper bears out. No others are ever shown."""
    return export.function.clauses if export.carried else []


def hashes(folder, skip=()):
    found = {}
    for base, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, folder)
            if relative not in skip:
                found[relative] = sha256(path)
    return dict(sorted(found.items()))


def lock(folder, seconds):
    """Locks a folder against other exports, and gives what holds the lock."""
    held, end = os.open(folder, os.O_RDONLY | os.O_DIRECTORY), time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return held
        except OSError:
            if time.monotonic() >= end:
                os.close(held)
                raise ExportError(f"another export is running in {os.path.abspath(folder)}. Try again when it is done") from None
            time.sleep(0.1)


class Exporter:
    def __init__(self, options, environment):
        self.options, self.environment = options, dict(environment)
        self.environment.pop("RL_CRATE", None)   # it names the crate here, and not the wrapper
        self.home = environment["RATTLE_LITEWAIT_HOME"]
        self.rattle = os.path.join(self.home, "bin/rattle")
        self.threads = environment.get("RL_THREADS", "2")
        self.project = Project(environment)
        self.name = self.project.name
        self.wrapper_name, self.root_name = f"{self.name}_export", f"{self.name}_export_heap"
        for taken in (self.wrapper_name, self.root_name):
            if taken in self.project.folders:
                raise ExportError(f"this uses a crate called '{taken}', which is a name that export needs. Rename it")
        self.wrapper_folder = os.path.abspath(os.path.join(WORK, "wrapper"))
        self.built = os.path.abspath(os.path.join(WORK, "built"))
        self.stage = os.path.abspath(os.path.join(WORK, "out"))

    # -- running things
    def run(self, command, what, cwd=None):
        done = subprocess.run(command, cwd=cwd, env=self.environment, stdin=subprocess.DEVNULL, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        if done.returncode:
            say(done.stdout.rstrip())
            raise ExportError(f"{what} failed, and the message is above. Nothing was exported")
        return done.stdout

    def step(self, name, crate, output, *words):
        self.run([self.rattle, name, "--threads", self.threads, "--library-crates", ",".join(STANDARD), "--crate-name", crate,
                  "--output", output, *words], f"the {name} step of '{crate}'")

    def rattle_litewait(self, command):
        """Runs rattle-litewait on the wrapper crate. It shows progress as it comes, and gives (worked, stdout, messages)."""
        process = subprocess.Popen([self.environment["RATTLE_LITEWAIT"], command], cwd=self.wrapper_folder, env=self.environment,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        messages = []

        def read():
            for line in process.stderr:
                messages.append(line)
                if re.fullmatch(r"  (contracts|theorem|typing) \w+\n", line):
                    say(line.rstrip())
        reader = threading.Thread(target=read)
        reader.start()
        out = process.stdout.read()
        reader.join()
        return process.wait() == 0, out, "".join(messages)

    # -- the steps
    def export(self):
        target = self.options.out
        self.check_target(target)
        self.has_previous = os.path.isfile(os.path.join(target, "manifest.json"))
        if not os.path.isfile(self.rattle):
            raise ExportError(f"no compiler at {self.rattle}. Set RATTLE_LITEWAIT_HOME to the bundle's folder")
        if not os.path.isfile(os.path.join(self.home, "proofs/logic.words")):
            raise ExportError("this needs a bundle with proofs, also with --unproved: without them nothing can tell whether a function has a "
                              "precondition")
        languages = self.languages()
        self.check_crate_name(languages)

        os.makedirs(WORK, exist_ok=True)
        # The lock is on the folder itself, so that nothing is left behind. It lasts as long as this program.
        self.project_lock = lock(".rattle-litewait", 0)
        shutil.rmtree(WORK, ignore_errors=True)
        crates = os.path.join(self.wrapper_folder, "crates")
        has_allocator = False
        for crate in self.project.order:
            copy_crate(self.project.folders[crate], os.path.join(crates, crate))
            has_allocator |= foreign_words(os.path.join(crates, crate))
        crate = Crate(self.name, os.path.join(crates, self.name))
        if not crate.functions:
            raise ExportError(self.nothing_marked(crate))
        library = Builder(crate, not self.options.unproved, self.options.safety_only).build()
        library.proof = "UNPROVED" if self.options.unproved else "PROVED"
        self.library = library
        conf = f"name {self.wrapper_name}\ndeps {self.name}\n"
        axioms = self.project.confs[self.name].get("axiom", [])
        conf += f"axiom {' '.join(axioms)}\n" if axioms else ""
        write(os.path.join(self.wrapper_folder, "rattle-litewait.conf"), conf)
        self.wrapper, self.has_allocator = Wrapper(library), has_allocator

        self.sources(languages)   # so that a name that a language refuses is found before the proof
        for export in library.exports:
            if not export.never_panics:
                say(f"warning: `{export.name}` may panic, and a panic ends the whole process of the app that calls it. "
                    "Mark it #[never_panics] or #[total], and Rattle checks that.")
        self.prove()
        library.axioms = axioms if library.is_proved else []
        self.compile(languages)
        self.package(languages)
        self.publish(target)
        self.report(target, languages)

    def nothing_marked(self, crate):
        names = [it.name for it in crate.other_functions if crate.path_of(it)]
        found = f" This crate has these: {', '.join(names[:12])}." if names else ""
        example = names[0] if names else "name"
        return (f"nothing is marked for export. Put a line `{MARK}` above each `pub fn` that other languages may call.{found}\n\n"
                f"    {MARK}\n    pub fn {example}(..")

    def check_crate_name(self, languages):
        """Refuses a name that would hide something else in one of the languages."""
        standard = getattr(sys, "stdlib_module_names", {"ctypes", "enum", "math", "numbers", "operator", "os", "typing", "sys", "json"})
        reserved = {"python": ("a module of Python's own", set(standard) | bind_python.RESERVED), "c": ("one of C's own headers", C_HEADERS),
                    "go": ("a word or a package of Go's own", bind_go.WORDS | C_HEADERS | {"fmt", "sync", "embed", "app", "main"}),
                    "java": ("a word of Java's", bind_java.WORDS | {"java", "javax"}),
                    "rust": ("a word or a crate of Rust's own", bind_rust.WORDS | {"std", "test", "proc_macro"})}
        for language in languages:
            what, names = reserved.get(language, ("", ()))
            if self.name in names:
                raise ExportError(f"the crate's name, '{self.name}', is also {what}. Give it another with a line 'name NAME' in rattle-litewait.conf, "
                                  "or leave that language out with --lang")

    def languages(self):
        wanted = self.options.lang or list(LANGUAGES)
        if not shutil.which("gcc"):
            raise ExportError("this needs gcc, which links the library. Ubuntu, Debian or WSL: sudo apt install gcc libc6-dev    "
                              "Fedora: sudo dnf install gcc glibc-devel")
        self.jni = None
        if "java" in wanted:
            compiler = shutil.which("javac")
            if compiler and shutil.which("jar"):
                homes = [self.environment.get("JAVA_HOME", ""), os.path.dirname(os.path.dirname(os.path.realpath(compiler)))]
                self.jni = next((os.path.join(it, "include") for it in homes if it and os.path.isfile(os.path.join(it, "include/jni.h"))), None)
            if not self.jni:
                if self.options.lang:
                    raise ExportError("the Java package needs a JDK (17 or later) with javac, jar and jni.h")
                say("note: no JDK with javac, jar and jni.h here, so there will be no Java package")
                wanted.remove("java")
        return wanted

    def write_wrapper(self):
        for name in ("src", "proofs"):
            shutil.rmtree(os.path.join(self.wrapper_folder, name), ignore_errors=True)
        for name, text in self.wrapper.files().items():
            write(os.path.join(self.wrapper_folder, name), text)

    def prove(self):
        """Proves the crate, and with it the wrapper. With --unproved, it proves only the wrapper, from the contracts of the crate, which
        is how the compiler says that each exported function asks nothing of its caller, and what its contract is."""
        library = self.library
        while True:
            self.write_wrapper()
            say(f"proving {self.name} and its C wrapper" if library.is_proved else
                f"checking that the exports of {self.name} ask nothing of their callers (its own proofs are skipped)")
            worked, out, messages = self.rattle_litewait("verify") if library.is_proved else self.prove_wrapper_only()
            if worked:
                if library.is_proved and (f"PROVED library {self.wrapper_name}:" not in out or "PARTLY" in out or "Left unproved" in out):
                    raise ExportError(f"the crate is only partly proved:\n{out.rstrip()}\nTake `unproved` out of its rattle-litewait.conf, or "
                                      "export it with --unproved")
                return
            if f"step of '{self.wrapper_name}' failed" not in messages:
                say(messages.rstrip())
                raise ExportError(("BLOCKED: " + (f"'{self.name}' isn't proved" if library.is_proved else f"'{self.name}' has errors, or contracts "
                                   "that can't be read")) + ", so nothing was exported" + self.still_there())
            blamed = self.wrapper.blame(messages)
            names = ", ".join(it.name for it in blamed) or "one of the exports"
            unmet = re.search(r"goal \S*requires", messages)
            repeating = [it for it in blamed or library.exports if it.carried and it.function.clauses]
            if unmet or not repeating:
                say(messages.rstrip())
                why = (f"{names} has a precondition, or calls for one, that a caller in another language can break" if unmet else
                       f"Rattle couldn't prove that {names} can be called with any argument")
                raise ExportError(f"BLOCKED: {why}, so nothing was exported" + self.still_there())
            if not self.options.safety_only:
                say(messages.rstrip())
                raise ExportError(
                    f"BLOCKED: Rattle couldn't prove that the C function for {', '.join(it.name for it in repeating)} meets the contract that its "
                    "source shows. Either the proof is too hard to find by itself, or that contract isn't the one of the function that the library "
                    "has. With --safety-only, export proves that it is safe to call, and shows no contract. Nothing was exported" + self.still_there())
            for export in repeating:
                export.carried = False
                say(f"note: `{export.name}` is exported without its contract, as Rattle couldn't prove it of the C function")

    def prove_wrapper_only(self):
        """Runs the steps `contracts` for each crate below, and `contracts` and `theorem` for the wrapper, as bin/rattle-litewait's
        `prove` does. A `contracts` step takes no proof of the code. It gives (worked, "", messages), as rattle_litewait does."""
        worked, _, messages = self.rattle_litewait("check")
        if not worked:
            return False, "", messages
        proofs, work = os.path.join(self.home, "proofs"), os.path.abspath(os.path.join(WORK, "contracts"))
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        logic = ["--logic-hashes", os.path.join(proofs, "logic.hashes"), "--checked-logic", os.path.join(proofs, "checked_logic")]
        for line in read_text(os.path.join(proofs, "logic.words")).splitlines():
            name, _, path = line.partition("=")
            if path:
                logic += ["--logic", f"{name}={os.path.join(proofs, path)}"]
        axioms = [word for name in self.project.confs[self.name].get("axiom", []) for word in ("--axiom", name)]

        def antt(folder, prefix=""):
            for base, _, names in sorted(os.walk(folder, followlinks=True)):
                for name in sorted(names):
                    if name.endswith(".antt"):
                        path = os.path.join(base, name)
                        yield from ("--antt", f"{prefix}{os.path.relpath(path, folder)}={path}")

        for crate in [*self.project.order, self.wrapper_name]:
            folder = "." if crate == self.wrapper_name else f"crates/{crate}"
            deps, below = self.deps(crate), self.below(crate)
            faces, contracts = [], []
            for dep in deps:
                base = os.path.join(self.home, "lib", dep) if dep in STANDARD else f".rattle-litewait/crates.d/{dep}"
                faces += ["--interface", f"{base}.rti", "--codegen-interface", f"{base}.rtc"]
            standard = [it for it in STANDARD if it in below]
            for dep in standard:
                contracts += ["--contracts", os.path.join(proofs, "lib", f"{dep}.contracts")]
            for dep in deps:
                if dep not in STANDARD:
                    contracts += ["--contracts", os.path.join(work, f"{dep}.contracts")]
            here = os.path.join(self.wrapper_folder, folder)
            specs = [*antt(f"{here}/specs"), *antt(f"{here}/lemmas", "Lemmas/"), *antt(f"{here}/proofs/Impls", "../proofs/Impls/")]
            if os.path.isfile(f"{here}/proofs/Impls.antt"):
                specs += ["--antt", f"../proofs/Impls.antt={here}/proofs/Impls.antt"]
            depth = [word for it in self.project.confs.get(crate, {}).get("type-depth", []) for word in ("--max-type-depth", it)]
            root, mine = os.path.normpath(f"{folder}/src/lib.rt"), os.path.join(work, crate)
            steps = [("contracts", f"{mine}.contracts", ["--library-crates", ",".join(standard), *depth, *faces, *contracts, *specs])]
            if crate == self.wrapper_name:
                steps.append(("theorem", f"{mine}.theorem", [*depth, *faces, *contracts, "--contracts", f"{mine}.contracts", *antt(f"{here}/proofs")]))
            for step, output, words in steps:
                say(f"  {step} {crate}")
                done = subprocess.run([self.rattle, step, "--threads", self.threads, "--crate-name", crate, "--output", output, *axioms, *logic,
                                       *words, "--untracked", root], cwd=self.wrapper_folder, env=self.environment, stdin=subprocess.DEVNULL, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
                if done.returncode or not os.path.getsize(output):
                    return False, "", f"{done.stdout}\nthe {step} step of '{crate}' failed"
        return True, "", ""

    def deps(self, crate):
        if crate == self.root_name:
            return ["core", "std", self.wrapper_name]
        return ["core", "std", self.name] if crate == self.wrapper_name else self.project.deps(crate)

    def below(self, crate):
        """All that a crate uses, also indirectly."""
        found = set()
        for dep in BELOW[crate] if crate in BELOW else self.deps(crate):
            found |= {dep} | self.below(dep)
        return found

    def still_there(self):
        return f". {self.options.out} still has the export from before" if self.has_previous else ""

    # -- machine code
    def base(self, crate):
        return os.path.join(self.home, "lib", crate) if crate in STANDARD else os.path.join(self.built, crate)

    def compile(self, languages):
        say("compiling")
        os.makedirs(self.built)
        crates, objects, release = [*self.project.order, self.wrapper_name], [], self.options.release
        roots = {it: f"crates/{it}/src/lib.rt" for it in self.project.order}
        roots[self.wrapper_name] = "src/lib.rt"
        if not self.has_allocator:
            crates.append(self.root_name)
            roots[self.root_name] = "heap/lib.rt"
            write(os.path.join(self.wrapper_folder, "heap/lib.rt"), ALLOCATOR)
        top = crates[-1]
        for index, crate in enumerate(crates):
            root = os.path.join(self.wrapper_folder, roots[crate])
            faces = []
            for dep in self.deps(crate):
                faces += ["--interface", self.base(dep) + ".rti", "--codegen-interface", self.base(dep) + ".rtc"]
            base = self.base(crate)
            if crate != top:
                self.step("interface", crate, base + ".rti", "--codegen-output", base + ".rtc", *faces, root)
            self.step("bodies", crate, base + ".rtb", "--export-output", base + ".rtg", *faces, root)
            if not release:
                below = [self.base(it) + ".rtg" for it in (*STANDARD, *crates[:index])]
                self.step("object", crate, base + ".rts", base + ".rtb", *below)
        if release:
            objects = [os.path.join(self.built, "program.rts")]
            below = [self.base(it) + ".rtb" for it in (*STANDARD, *crates[:-1])]
            self.step("object", top, objects[0], self.base(top) + ".rtb", *below, "-O3", "--whole-program")
        else:
            objects = [self.base(it) + ".rts" for it in (*STANDARD, *crates)]

        self.top = top
        write(os.path.join(self.built, f"{self.name}.h"), bind_c.header(self.library))
        self.run([self.rattle, "imports", "--crate-name", top, "--output", os.path.join(self.built, "imports.o"), *objects],
                 "the imports step")
        self.libraries = {"c": self.join("lib", None, [], objects)}
        if "node" in languages:
            self.libraries["node"] = self.join("node", bind_node.glue(self.library), [], objects)
        if "java" in languages:
            self.libraries["java"] = self.join("jni", bind_java.glue(self.library), [f"-I{self.jni}", f"-I{self.jni}/linux"], objects)

    def join(self, kind, glue, flags, objects):
        """Links an image with the system's tools, and joins Rattle's code to it, as upstream's ffi/README.md says."""
        image, library = os.path.join(self.built, f"{kind}.image"), os.path.join(self.built, f"{kind}.so")
        parts = [os.path.join(self.built, "imports.o")]
        if glue:
            source = os.path.join(self.built, f"glue_{kind}.c")
            write(source, glue)
            parts.append(os.path.join(self.built, f"glue_{kind}.o"))
            self.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-fvisibility=hidden", "-fstack-protector-strong",
                      f"-I{self.built}", *flags, "-c", source, "-o", parts[-1]], f"compiling the glue for {kind}")
        undefined = [] if kind == "node" else ["-Wl,-z,defs"]   # node itself has Node-API's functions
        # A thread runs Rattle's code as it ends, so the library has to stay loaded.
        self.run(["gcc", "-shared", "-Wl,-z,nodelete", "-Wl,-z,now", *undefined, f"-Wl,-soname,lib{self.name}.so", *parts, "-lm", "-pthread",
                  "-o", image], f"linking the image for {kind}")
        self.step("link", self.top, library, "--unproved", "--image", image, *objects)
        os.chmod(library, 0o755)
        return library

    # -- packages
    def sources(self, languages):
        """The files that each package's language reads, by the folder and then the path."""
        library, texts = self.library, {}
        for language in languages:
            files = {"c": bind_c, "python": bind_python, "node": bind_node, "java": bind_java, "rust": bind_rust, "go": bind_go}[language].files
            texts[language] = files(library) if language in ("c", "java") else files(library, VERSION)
        if "go" in texts:
            texts["go"].update(bind_c.files(library))
        return texts

    def package(self, languages):
        name = self.name
        shutil.rmtree(self.stage, ignore_errors=True)

        def put(folder, files):
            for path, text in files.items():
                write(os.path.join(self.stage, folder, path), text)

        def put_library(kind, path):
            os.makedirs(os.path.dirname(os.path.join(self.stage, path)), exist_ok=True)
            shutil.copy(self.libraries[kind], os.path.join(self.stage, path))

        for language, files in self.sources(languages).items():
            put(language, files)
        if "c" in languages:
            put_library("c", f"c/lib{name}.so")
        if "python" in languages:
            put_library("c", f"python/{name}/lib{name}.so")
        if "node" in languages:
            put_library("node", f"node/{name}.node")
        if "rust" in languages:
            put_library("c", f"rust/lib{name}.so")
        if "go" in languages:
            put_library("c", f"go/lib{name}.so")
        if "java" in languages:
            self.make_jar()
        put("wrapper", self.wrapper.files())
        if not self.has_allocator:
            put("wrapper", {"heap/lib.rt": ALLOCATOR})
        write(os.path.join(self.stage, "README.md"), self.readme(languages))
        write(os.path.join(self.stage, "manifest.json"), json.dumps(self.manifest(languages), indent=2, ensure_ascii=False) + "\n")

    def make_jar(self):
        classes = os.path.join(self.built, "classes")
        source = os.path.join(self.stage, "java/src", self.name)
        os.makedirs(os.path.join(classes, self.name))
        self.run(["javac", "--release", "17", "-Xlint:all", "-Werror", "-d", classes, *sorted(os.path.join(source, it) for it in os.listdir(source))],
                 "compiling the Java classes")
        shutil.copy(self.libraries["java"], os.path.join(classes, self.name, f"lib{self.name}_jni.so"))
        self.run(["jar", "--create", "--file", os.path.join(self.stage, f"java/{self.name}.jar"), "--date", "2000-01-01T00:00:00Z",
                  "-C", classes, "."], "making the jar")

    def manifest(self, languages):
        library = self.library
        bundle = json.loads(read_text(os.path.join(self.home, "manifest.json"))) if os.path.isfile(os.path.join(self.home, "manifest.json")) else {}
        with open(self.libraries["c"], "rb") as file:
            versions = {tuple(map(int, it.split(b"."))) for it in re.findall(rb"GLIBC_(\d+(?:\.\d+)+)", file.read())}
        functions = []
        for export in library.exports:
            functions.append({
                "name": export.name,
                "symbol": export.symbol,
                "signature": export.function.signature,
                "c_prototype": bind_c.prototype(export),
                "contract": [{"clause": " ".join(filter(None, [kind, label])), "text": " ".join(text.split())}
                             for kind, label, text in shown_clauses(export)],
                "contract_left_out": LEFT_OUT if not export.carried and export.function.clauses else None,
                "c_contract": [{"clause": head, "text": text} for head, text in export.repeated],
                "proved": library.is_proved,
                "never_panics": export.never_panics and library.is_proved,
                "always_ends": export.is_total and library.is_proved,
                "wrapper_proof": ("none" if not library.is_proved else "safety and this contract" if shown_clauses(export) else "safety"),
                "source": export.function.where,
            })
        return {
            "made_by": TOOL,
            "format": 1,
            "crate": self.name,
            "proof": library.proof,
            "proved": library.is_proved,
            "covers": COVERED if library.is_proved else UNCHECKED,
            "does_not_cover": NOT_COVERED,
            "axioms": library.axioms,
            "trusts": "The standard library's proofs came checked in the bundle, so a PROVED here trusts whoever made that." if library.is_proved else None,
            "functions": functions,
            "languages": languages,
            "optimized": "O3" if self.options.release else "dev",
            "platform": {"os": "linux", "arch": "x86-64", "glibc": ".".join(map(str, max(versions))) + " or later" if versions else None},
            "upstream": {"repository": bundle.get("upstream_repository"), "commit": bundle.get("upstream_commit")},
            "compiler_sha256": sha256(self.rattle),
            "gcc": subprocess.run(["gcc", "-dumpfullversion"], text=True, stdout=subprocess.PIPE, check=False).stdout.strip(),
            "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
            "source_sha256": {crate: hashes(os.path.join(self.wrapper_folder, "crates", crate)) for crate in self.project.order},
            "files_sha256": hashes(self.stage),
        }

    def readme(self, languages):
        library, name = self.library, self.name
        first = library.exports[0].name
        text = f"# {name}: {library.proof}\n\nWritten by `rattle-litewait export`. "
        if library.is_proved:
            text += (f"{COVERED}\n\nThe proof does **not** cover:\n\n" + "".join(f"- {it}\n" for it in NOT_COVERED)
                     + ("" if not library.axioms else f"\nIt holds only if these axioms do: {', '.join(library.axioms)}.\n"))
        else:
            text += "**Nobody checked its contracts, or that it is safe.** Use it to try things out, and export it with proofs before you rely on it.\n"
        text += "\n`manifest.json` has each function's contract, the hashes, and the version of Rattle. `wrapper/` has the C wrapper's source.\n"
        text += "\n| Function | Contract | If it panics |\n|---|---|---|\n"
        for export in library.exports:
            clauses = "; ".join(f"{' '.join(filter(None, [kind, label]))} `{' '.join(body.split())}`" for kind, label, body in shown_clauses(export))
            panics = "never" if export.never_panics and library.is_proved else "the process ends"
            if not export.carried and export.function.clauses:
                clauses = LEFT_OUT
            text += f"| `{export.function.signature}` | {clauses.replace('|', chr(92) + '|') or 'only that it is safe'} | {panics} |\n"
        usage = {
            "python": f"Copy `python/{name}/` into your app, or run `pip install ./python`. Python 3.9 or later.\n\n```python\nimport {name}\nprint({name}.PROVED)\nhelp({name}.{first})\n```",
            "node": f"`npm install ./node`, or copy that folder. Node.js 18 or later. TypeScript types are included.\n\n```js\nconst {name} = require('{bind_node.json.loads(bind_node.files(library, VERSION)['package.json'])['name']}');\nconsole.log({name}.PROVED);\n```",
            "java": f"Put `java/{name}.jar` on the class path. Java 17 or later. From Java 24 on, add `--enable-native-access=ALL-UNNAMED`.\n\n```java\nimport {name}.{bind_java.camel(name, first_up=True)};\n```",
            "rust": f"In Cargo.toml:\n\n```toml\n[dependencies]\n{name} = {{ path = \"path/to/rust\" }}\n```",
            "go": f"It needs cgo, and so gcc.\n\n```sh\ngo mod edit -require={name}@v0.0.0 -replace={name}=path/to/go\n```",
            "c": f"```sh\ngcc app.c -I c -L c -l{name} -Wl,-rpath,'$ORIGIN' -o app      # with lib{name}.so beside the app\n```\n\n`c/{name}.h` works in C++ too, and says how lists and texts cross.",
        }
        titles = {"python": "Python", "node": "Node.js", "java": "Java", "rust": "Rust", "go": "Go", "c": "C and C++"}
        return text + "".join(f"\n## {titles[it]}\n\n{usage[it]}\n" for it in languages)

    def publish(self, target):
        """Puts the finished folder in place in one step, so that nobody sees half of one."""
        parent = os.path.dirname(os.path.abspath(target))
        os.makedirs(parent, exist_ok=True)
        new, old = (os.path.join(parent, f".{os.path.basename(target)}.{kind}.{os.getpid()}") for kind in ("new", "old"))
        held = lock(parent, 60) if not os.path.samefile(parent, ".rattle-litewait") else os.dup(self.project_lock)
        try:
            shutil.rmtree(new, ignore_errors=True)
            shutil.move(self.stage, new)
            expected = json.loads(read_text(os.path.join(new, "manifest.json")))["files_sha256"]
            if hashes(new, skip=("manifest.json",)) != expected:
                raise ExportError("the finished files changed while export was running. Nothing was exported. Try again")
            self.check_target(target)
            if os.path.lexists(target):
                os.rename(target, old)
            os.rename(new, target)
        finally:
            for folder in (new, old):
                shutil.rmtree(folder, ignore_errors=True)
            os.close(held)

    def check_target(self, target):
        manifest = os.path.join(target, "manifest.json")
        if os.path.isdir(target) and os.listdir(target) and not (os.path.isfile(manifest) and TOOL in read_text(manifest)[:400]):
            raise ExportError(f"{target} isn't empty, and `{TOOL}` didn't make it. Choose another folder with --out")

    def report(self, target, languages):
        library = self.library
        if library.is_proved:
            print(f"EXPORTED {self.name} to {target} for {', '.join(languages)}: its source is PROVED, and the compiled library isn't covered")
            print(f"Axioms: {', '.join(library.axioms) or 'none'}")
        else:
            print(f"EXPORTED {self.name} to {target} for {', '.join(languages)}: UNPROVED, so no proof was checked, and even safe code can corrupt memory")
        for export in library.exports:
            print(f"  {bind_c.prototype(export)}")
        print(f"See {target}/README.md")


def main():
    parser = argparse.ArgumentParser(
        prog="rattle-litewait export", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Makes packages that Python, Node.js, Java, Rust, Go and C apps can import, from a proved Rattle library.",
        epilog=f"Put a line `{MARK}` above each `pub fn` that other languages may call, and run this in the library's folder.\n"
               "It proves the crate and a C wrapper first, and stops if that fails. A function with a `requires` is refused,\n"
               "since no other language can prove it. docs/EXPORT.md has the types, the threads and what the proof covers.")
    parser.add_argument("--out", metavar="DIR", default="export", help="where the packages go (default: export)")
    parser.add_argument("--lang", metavar="LIST", help=f"some of {','.join(LANGUAGES)} (default: all)")
    parser.add_argument("--release", action="store_true", help="optimize the library with -O3")
    parser.add_argument("--safety-only", action="store_true",
                        help="export a function also if its C wrapper can't be proved to meet its contract, and leave that out")
    parser.add_argument("--unproved", action="store_true", help="skip the crate's proofs, and mark everything UNPROVED")
    options = parser.parse_args()
    if options.lang is not None:
        options.lang = list(dict.fromkeys(filter(None, options.lang.split(","))))
        wrong = [it for it in options.lang if it not in LANGUAGES]
        if wrong or not options.lang:
            parser.error(f"--lang takes some of {','.join(LANGUAGES)}, and not '{','.join(wrong)}'")
    options.out = options.out.rstrip("/") or parser.error("--out needs a folder")
    try:
        Exporter(options, os.environ).export()
    except ExportError as error:
        say(f"rattle-litewait: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

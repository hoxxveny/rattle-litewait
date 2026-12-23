import pytest

from studio.common.buildfiles import (
    ConfigError,
    ProjectConfig,
    build_bazel,
    crate_name_from,
    crate_root,
    module_bazel,
    unproved_argv,
)


def test_build_file_matches_the_guides_rule():
    text = build_bazel(ProjectConfig(crate_name="bank"))
    assert 'load("@rattle//bazel:rules.bzl", "rattle_binary")' in text
    assert 'name = "bank",' in text and 'deps = ["@rattle//library/std"],' in text
    assert "o3" not in text and "axioms" not in text


def test_library_rule_and_options():
    text = build_bazel(ProjectConfig(crate_name="shapes", kind="library", const_eval=True,
                                     axioms=["Prim.Axiom.lem", "Prim.Axiom.ac"]))
    assert "rattle_library(" in text and "const_eval = True," in text
    assert 'axioms = ["Prim.Axiom.lem", "Prim.Axiom.ac"],' in text


def test_module_file_uses_local_path_override_like_tests_outside():
    text = module_bazel("/opt/rattle/src/rattle")
    assert 'bazel_dep(name = "rattle")' in text
    assert 'module_name = "rattle",' in text and 'path = "/opt/rattle/src/rattle",' in text


def test_unproved_command_matches_upstream_readme():
    argv = unproved_argv("build/rattle", ProjectConfig(crate_name="bank"), "tests/first_programs/bank/src/main.rt",
                         "bazel-bin/library", "build/bank")
    # The README's command (plus a thread cap), with each .rti at bazel-bin/library/NAME.rti instead of bazel-bin/library/NAME/NAME.rti.
    assert argv == [
        "build/rattle", "build", "--unproved", "--threads", "2", "--crate-name", "bank", "--output", "build/bank",
        "--library-crates", "core,os,access,heap,global,alloc,std",
        "core=bazel-bin/library/core.rti", "os=bazel-bin/library/os.rti", "access=bazel-bin/library/access.rti",
        "heap=bazel-bin/library/heap.rti", "global=bazel-bin/library/global.rti",
        "alloc=bazel-bin/library/alloc.rti", "std=bazel-bin/library/std.rti",
        "bank=tests/first_programs/bank/src/main.rt,core,std",
    ]


def test_crate_names_and_roots():
    assert crate_name_from("My First Crate!") == "my_first_crate"
    assert crate_name_from("123") == "app_123"
    assert crate_name_from("fn") == "fn_app"
    assert crate_root({"src/main.rt"}, "binary") == "src/main.rt"
    assert crate_root({"src/main.rs"}, "binary") == "src/main.rs"
    with pytest.raises(ConfigError):
        crate_root({"src/lib.rt"}, "binary")
    with pytest.raises(ConfigError):
        ProjectConfig(crate_name="x", deps=["serde"]).validate()
    with pytest.raises(ConfigError):
        build_bazel(ProjectConfig(crate_name="Bad-Name"))

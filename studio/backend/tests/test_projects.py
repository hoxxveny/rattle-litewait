import io
import zipfile


def new_project(browser, **body):
    response = browser.post("/api/projects", json={"name": "My First Crate", **body})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_from_default_upstream_template(browser):
    browser.register()
    project = new_project(browser)
    assert project["crate_name"] == "my_first_crate" and project["kind"] == "binary"
    paths = {f["path"] for f in project["files"]}
    assert "src/main.rt" in paths and "expected-output.txt" in paths
    main = browser.get(f"/api/projects/{project['id']}/files/src/main.rt").json()
    assert "#![dialect(Rust)]" in main["content"] and "Anthropic PBC" in main["content"]
    assert 'rattle_binary(' in project["generated_files"]["BUILD.bazel"]
    assert 'name = "my_first_crate"' in project["generated_files"]["BUILD.bazel"]


def test_templates_listed_untested_without_toolchain(browser):
    templates = browser.get("/api/templates").json()["templates"]
    assert len(templates) >= 30
    assert {t["status"] for t in templates} == {"untested"}
    browser.register()
    project = new_project(browser, template_id="contracts-max")
    assert project["kind"] == "library"
    paths = {f["path"] for f in project["files"]}
    assert {"src/lib.rt", "specs/Lib.antt", "proofs/Lib.antt"} <= paths


def test_file_rules(browser):
    browser.register()
    pid = new_project(browser)["id"]
    ok = browser.put(f"/api/projects/{pid}/files/src/util.rt", json={"content": "fn helper() {}\n"})
    assert ok.status_code == 200
    for bad in ["BUILD.bazel", "src/BUILD.bazel", "MODULE.bazel", "../etc/passwd", "src/../x.rt",
                "notes.txt", "src/a.antt", "specs/x.rt", "src/.hidden.rt"]:
        response = browser.put(f"/api/projects/{pid}/files/{bad}", json={"content": "x"})
        assert response.status_code in (400, 404), (bad, response.status_code)
    big = browser.put(f"/api/projects/{pid}/files/src/big.rt", json={"content": "x" * (600 * 1024)})
    assert big.status_code in (413, 422)


def test_folders_rename_delete_and_conflicts(browser):
    browser.register()
    pid = new_project(browser)["id"]
    assert browser.post(f"/api/projects/{pid}/dirs", json={"path": "src/game"}).status_code == 201
    saved = browser.put(f"/api/projects/{pid}/files/src/game/board.rt", json={"content": "// board\n"}).json()
    stale = browser.put(f"/api/projects/{pid}/files/src/game/board.rt",
                        json={"content": "// mine\n", "base_sha256": "0" * 64})
    assert stale.status_code == 409
    fresh = browser.put(f"/api/projects/{pid}/files/src/game/board.rt",
                        json={"content": "// mine\n", "base_sha256": saved["sha256"]})
    assert fresh.status_code == 200
    assert browser.post(f"/api/projects/{pid}/rename",
                        json={"from_path": "src/game", "to_path": "src/play"}).status_code == 200
    paths = {f["path"] for f in browser.get(f"/api/projects/{pid}").json()["files"]}
    assert "src/play/board.rt" in paths and "src/game/board.rt" not in paths
    assert browser.delete(f"/api/projects/{pid}/files/src/play").json()["deleted"] == 2


def test_users_cannot_see_each_others_projects(browser, make_browser):
    browser.register()
    pid = new_project(browser)["id"]
    eve = make_browser()
    eve.register(email="eve@example.com")
    assert eve.get(f"/api/projects/{pid}").status_code == 404
    assert eve.get(f"/api/projects/{pid}/files/src/main.rt").status_code == 404
    assert eve.put(f"/api/projects/{pid}/files/src/main.rt", json={"content": "x"}).status_code == 404
    assert eve.delete(f"/api/projects/{pid}").status_code == 404
    assert eve.get(f"/api/projects/{pid}/export").status_code == 404
    assert eve.get("/api/projects").json()["projects"] == []


def test_settings_validation_and_generated_build_file(browser):
    browser.register()
    pid = new_project(browser)["id"]
    response = browser.put(f"/api/projects/{pid}", json={"settings": {"o3": True, "axioms": ["Prim.Axiom.lem"]}})
    assert response.status_code == 200
    build_file = response.json()["generated_files"]["BUILD.bazel"]
    assert "o3 = True," in build_file and 'axioms = ["Prim.Axiom.lem"],' in build_file
    assert browser.put(f"/api/projects/{pid}", json={"settings": {"deps": ["evil"]}}).status_code == 400
    assert browser.put(f"/api/projects/{pid}", json={"settings": {"axioms": ["My.Axiom"]}}).status_code == 400
    assert browser.put(f"/api/projects/{pid}", json={"crate_name": "fn"}).status_code == 400


def test_snapshots_restore_export_import(browser):
    browser.register()
    pid = new_project(browser)["id"]
    checkpoint = browser.post(f"/api/projects/{pid}/snapshots", json={"label": "before"}).json()
    browser.put(f"/api/projects/{pid}/files/src/main.rt", json={"content": "// changed\n"})
    restored = browser.post(f"/api/projects/{pid}/snapshots/{checkpoint['id']}/restore")
    assert restored.status_code == 200
    main = browser.get(f"/api/projects/{pid}/files/src/main.rt").json()["content"]
    assert "#![dialect(Rust)]" in main
    reasons = [s["reason"] for s in browser.get(f"/api/projects/{pid}/snapshots").json()["snapshots"]]
    assert "restore" in reasons and "checkpoint" in reasons

    exported = browser.get(f"/api/projects/{pid}/export")
    assert exported.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(exported.content)).namelist()
    assert "my_first_crate/src/main.rt" in names and "my_first_crate/BUILD.bazel" in names

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("thing/src/main.rt", "fn main() {}\n")
        z.writestr("thing/BUILD.bazel", "genrule(name='pwn', cmd='curl evil')")
        z.writestr("thing/../../escape.rt", "x")
        z.writestr("thing/specs/Lib.antt", "-- spec\n")
    response = browser.post("/api/projects/import", data={"name": "Imported thing"},
                            files={"archive": ("thing.zip", archive.getvalue(), "application/zip")})
    assert response.status_code == 201, response.text
    body = response.json()
    paths = {f["path"] for f in body["project"]["files"]}
    assert {"src/main.rt", "specs/Lib.antt"} <= paths and "BUILD.bazel" not in paths
    assert any("BUILD.bazel" in s for s in body["skipped"])

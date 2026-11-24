"""Configuration editing and workspace files."""

import subprocess

from qualix_web.config_files import set_node
from tests.conftest import HEADERS, login, make_client, write


def test_read_validate_and_save(client, project):
    document = client.get("/api/v1/config").json()
    assert document["format"] == "yaml" and document["writable"]
    assert document["content"].startswith("# The test project")
    invalid = document["content"].replace(
        "autoload_plugins: false", "autoload_plugins: false\njbos: 2"
    )
    check = client.post(
        "/api/v1/config/validate", headers=HEADERS, json={"content": invalid}
    ).json()
    assert check["valid"] is False and check["errors"][0]["location"] == "jbos", check
    response = client.put(
        "/api/v1/config", headers=HEADERS, json={"content": invalid, "etag": document["etag"]}
    )
    assert response.status_code == 422 and response.json()["check"]["valid"] is False
    assert project.read_text() == document["content"]  # nothing written
    stale = client.put(
        "/api/v1/config", headers=HEADERS, json={"content": document["content"], "etag": '"old"'}
    )
    assert stale.status_code == 409
    changed = document["content"].replace("app:", "application:")
    saved = client.put(
        "/api/v1/config", headers=HEADERS, json={"content": changed, "etag": document["etag"]}
    ).json()
    assert saved["check"]["valid"] and saved["etag"] != document["etag"]
    assert "application" in [c["name"] for c in client.get("/api/v1/graph").json()["components"]]
    assert not list(project.parent.glob(".qualix-web-*"))  # no candidate left behind


def test_patch_node_keeps_comments(client, project):
    document = client.get("/api/v1/config").json()
    result = client.patch(
        "/api/v1/config/node",
        headers=HEADERS,
        json={
            "path": ["components", "lib", "tasks", "test", "timeout"],
            "value": "5m",
            "etag": document["etag"],
        },
    ).json()
    content = project.read_text()
    assert "# The test project" in content and "# kept here" in content
    assert "timeout: 5m" in content and result["content"] == content
    assert client.get("/api/v1/graph").json()["tasks"][1]["timeout_sec"] == 300
    client.patch(
        "/api/v1/config/node",
        headers=HEADERS,
        json={
            "path": ["components", "lib", "tasks", "test", "timeout"],
            "value": None,
            "etag": result["etag"],
        },
    )
    assert "timeout" not in project.read_text()
    invalid = client.patch(
        "/api/v1/config/node",
        headers=HEADERS,
        json={"path": ["components", "lib", "tasks", "test", "timout"], "value": 1},
    )
    assert invalid.status_code == 422


def test_set_node_formats():
    toml = '# head\nproject = "p"\n\n[tasks.t]\nrun = "make"  # build\n'
    updated = set_node(toml, "toml", ["tasks", "t", "timeout"], "1m")
    assert "# head" in updated and "# build" in updated and 'timeout = "1m"' in updated
    assert '"x": 1' in set_node('{"a": 1}', "json", ["x"], 1)
    yaml_text = "a:\n  b: [1, 2]  # list\n"
    assert set_node(yaml_text, "yaml", ["a", "b", 0], None).count("2") == 1


def test_included_files_can_be_edited(project, tmp_path):
    write(
        project.parent / "more" / "extra.yaml",
        "components:\n  extra:\n    tasks:\n      t: {run: 'true'}\n",
    )
    project.write_text(
        project.read_text().replace(
            "autoload_plugins: false", "autoload_plugins: false\ninclude: [more/*.yaml]"
        )
    )
    client, _settings = make_client(project)
    with client:
        files = client.get("/api/v1/config").json()["files"]
        extra = str((project.parent / "more" / "extra.yaml").resolve())
        assert extra in files
        document = client.get("/api/v1/config", params={"file": extra}).json()
        bad = client.put(
            "/api/v1/config",
            headers=HEADERS,
            json={
                "file": extra,
                "content": document["content"] + "      u: {}\n",
                "etag": document["etag"],
            },
        )
        assert bad.status_code == 422  # validated with the main file, original restored
        assert (project.parent / "more" / "extra.yaml").read_text() == document["content"]
        assert client.get("/api/v1/config", params={"file": "/etc/passwd"}).status_code == 403


def test_git_commit_and_admin_only(project):
    subprocess.run(["git", "init", "-q", str(project.parent)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(project.parent),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        ],
        check=True,
    )
    client, settings = make_client(project, auth="local", git_commit=True)
    from qualix_web.auth import UserStore

    UserStore(settings.users_file).set("op", "op-password", "operator")
    UserStore(settings.users_file).set("adm", "adm-password", "admin")
    with client:
        login(client, "op")
        document = client.get("/api/v1/config").json()
        assert document["writable"] is False
        assert (
            client.put(
                "/api/v1/config",
                headers=HEADERS,
                json={"content": document["content"], "etag": document["etag"]},
            ).status_code
            == 403
        )
        login(client, "adm")
        client.put(
            "/api/v1/config",
            headers=HEADERS,
            json={
                "content": document["content"] + "\n# reviewed\n",
                "etag": document["etag"],
                "message": "Review config",
            },
        )
    log = subprocess.run(
        ["git", "-C", str(project.parent), "log", "-1", "--format=%s%n%b"],
        capture_output=True,
        text=True,
    ).stdout
    assert "Review config" in log and "Changed by adm" in log


def test_files_listing_is_confined(client, project):
    listing = client.get("/api/v1/files").json()
    names = [e["name"] for e in listing["entries"]]
    assert "qualix.yaml" in names
    assert client.get("/api/v1/files", params={"path": "../"}).status_code == 403
    assert client.get("/api/v1/files", params={"path": "qualix.yaml"}).status_code == 404


def test_patch_changes_only_the_edited_line():
    original = (
        "# components\ncomponents:\n  net:       {use: c-lib}   # aligned\n"
        "  storage:   {use: c-lib, vars: {failing_tests: 2}}\n"
    )
    updated = set_node(original, "yaml", ["components", "storage", "vars", "failing_tests"], 0)
    before, after = original.splitlines(), updated.splitlines()
    assert [b for b, a in zip(before, after) if b != a] == [before[3]]
    assert "failing_tests: 0" in after[3]

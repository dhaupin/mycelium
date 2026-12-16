import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/check_release.py"
PUBLISHED_SCRIPT = ROOT / "scripts/check_published.py"


def _run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _version():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]


def test_release_versions_agree():
    result = _run()
    assert result.returncode == 0, result.stderr
    assert _version() in result.stdout


def test_release_tag_matches_packaged_version():
    result = _run("--tag", f"v{_version()}")
    assert result.returncode == 0, result.stderr


def test_release_tag_mismatch_fails():
    result = _run("--tag", "v999.999.999")
    assert result.returncode == 1
    assert "does not match" in result.stderr


def test_lockfiles_and_site_do_not_drift():
    version = _version()
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == version
    assert lock["packages"][""]["version"] == version
    cargo_lock = tomllib.loads((ROOT / "Cargo.lock").read_text(encoding="utf-8"))
    assert next(
        package["version"]
        for package in cargo_lock["package"]
        if package["name"] == "mycelium-db"
    ) == version
    site = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert "version" not in site
    site_lock = json.loads(
        (ROOT / "web" / "package-lock.json").read_text(encoding="utf-8")
    )
    assert "version" not in site_lock
    assert "version" not in site_lock["packages"][""]


def test_publish_workflow_publishes_python_and_npm():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "publish:" in workflow
    assert "tags: ['v*']" in workflow
    assert "npm publish --provenance" in workflow
    assert "id-token: write" in workflow
    assert "NPM_TOKEN" not in workflow
    assert "NODE_AUTH_TOKEN" not in workflow
    assert "pypa/gh-action-pypi-publish" in workflow
    assert "inputs.mode == 'dry-run' && 'dry-run' || 'npm'" in workflow


def test_publish_workflow_publishes_the_crate_with_oidc():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "publish-crates:" in workflow
    assert "rust-lang/crates-io-auth-action@" in workflow
    assert "CARGO_REGISTRY_TOKEN: ${{ steps.auth.outputs.token }}" in workflow
    assert "https://crates.io/api/v1/crates/$NAME/$VERSION" in workflow
    assert "cargo publish -p mycelium-db" in workflow
    assert "inputs.mode == 'dry-run' && 'dry-run' || 'crates-io'" in workflow


def test_published_version_parsers():
    spec = importlib.util.spec_from_file_location(
        "check_published", PUBLISHED_SCRIPT
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.local_version() == _version()
    assert module.published_version("npm", {"version": "1.2.3"}) == "1.2.3"
    assert (
        module.published_version("PyPI", {"info": {"version": "1.2.3"}}) == "1.2.3"
    )
    assert (
        module.published_version("crates.io", {"crate": {"max_version": "1.2.3"}})
        == "1.2.3"
    )


def test_deploy_is_the_canonical_release_runbook():
    deploy = (ROOT / "DEPLOY.md").read_text(encoding="utf-8")
    assert "### First-publish status" in deploy
    assert "### Bootstrap commands" in deploy
    assert "### Automated flow after the first publish" in deploy
    assert "| npm | `mycelium-db` |" in deploy
    assert "| crates.io | `mycelium-db` |" in deploy
    assert "python scripts/check_published.py" in deploy


def test_release_builds_native_wheels_from_the_crate():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "--manifest-path crates/mycelium-core/Cargo.toml" in workflow
    assert "PyO3/maturin-action@e83996d129638aa358a18fbd1dfb82f0b0fb5d3b" in workflow
    assert "pip install --find-links dist mycelium-db-native" in workflow

    publish_workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "publish-pypi-native:" in publish_workflow
    assert "--manifest-path crates/mycelium-core/Cargo.toml" in publish_workflow
    assert "https://pypi.org/pypi/mycelium-db-native/$V/json" in publish_workflow
    assert "inputs.mode == 'dry-run' && 'dry-run' || 'pypi'" in publish_workflow

    test_workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(
        encoding="utf-8"
    )
    assert "pip install --no-index --find-links dist mycelium-db-native" in test_workflow


def test_ci_packs_and_installs_the_npm_tarball():
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "npm-pack:" in workflow
    assert "npm install \"$GITHUB_WORKSPACE\"/mycelium-db-*.tgz" in workflow
    assert "require('mycelium-db')" in workflow


def test_ci_installs_the_built_python_wheel():
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "python-wheel:" in workflow
    assert "/tmp/wheel-venv/bin/pip install dist/*.whl" in workflow
    assert "from mycelium import MyceliumDB" in workflow


def test_publish_metadata_points_at_the_public_project():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    assert project["authors"] == [{"name": "Creadev.org"}]
    assert project["maintainers"] == [{"name": "dhaupin"}]
    assert project["urls"]["Homepage"] == "https://mycelium.creadev.org"
    assert project["urls"]["Repository"] == "https://github.com/dhaupin/mycelium"

    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert package["author"] == "Creadev.org"
    assert package["contributors"] == [{"name": "dhaupin"}]
    assert package["bugs"]["url"] == "https://github.com/dhaupin/mycelium/issues"
    assert "vector-database" in package["keywords"]
    assert package["scripts"]["prepublishOnly"] == "npm run check:package"


def test_native_wheel_uses_an_available_pypi_name():
    native = tomllib.loads(
        (ROOT / "crates/mycelium-core/pyproject.toml").read_text(encoding="utf-8")
    )
    assert native["project"]["name"] == "mycelium-db-native"
    assert native["tool"]["maturin"]["module-name"] == "mycelium_core"


def test_cargo_package_uses_the_public_product_name():
    cargo = tomllib.loads(
        (ROOT / "crates/mycelium-core/Cargo.toml").read_text(encoding="utf-8")
    )
    assert cargo["package"]["name"] == "mycelium-db"
    assert cargo["lib"]["name"] == "mycelium_core"


def test_verify_only_rechecks_all_registries():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    verify_job = workflow.split("  verify:\n", 1)[1]
    assert "inputs.mode == 'verify-only'" in verify_job
    assert "gh release download" in verify_job
    assert "scripts/verify_release.py" in verify_job
    assert "--python-dist" in verify_job
    assert "--native-dist" in verify_job
    assert "--npm-dist" in verify_job
    assert "--crate-dist" in verify_job
    assert verify_job.index("scripts/verify_release.py") < verify_job.index(
        "coreforge verify-release --npm"
    )
    assert "needs.release.result == 'success'" in verify_job
    assert "id: npm_ladder" in verify_job
    assert "name: the post-publish npm trust ladder" in verify_job
    assert "name: the GitHub Release trust ladder" in verify_job
    assert verify_job.index("verify-release --npm") < verify_job.index(
        "verify-release --gh"
    )
    assert "steps.npm_ladder.outcome != 'skipped'" in verify_job


def test_manual_publish_requires_a_live_version():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    publish_job = workflow.split("  publish:\n", 1)[1].split(
        "  publish-pypi:\n", 1
    )[0]
    assert "TAG_TYPE: ${{ github.ref_type }}" in publish_job
    assert "MODE: ${{ inputs.mode }}" in publish_job
    assert "registry.npmjs.org/$NAME/$V" in publish_job
    assert "pypi.org/pypi/mycelium-db/$V/json" in publish_job
    assert "pypi.org/pypi/mycelium-db-native/$V/json" in publish_job
    assert "crates.io/api/v1/crates/mycelium-db/$V" in publish_job
    assert "requires $V to be live on npm, PyPI, native PyPI, and crates.io" in publish_job


def _publish_gate_script():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    gate = workflow.split("      - id: gate\n", 1)[1]
    gate = gate.split("\n      - name:", 1)[0]
    lines = gate.splitlines()
    start = lines.index("        run: |") + 1
    script = []
    for line in lines[start:]:
        if line.startswith("          "):
            script.append(line[10:])
        elif not line.strip():
            script.append("")
        else:
            break
    return "\n".join(script) + "\n"


def test_manual_publish_gate_refuses_unpublished_and_accepts_live_version(tmp_path):
    if os.name == "nt":
        pytest.skip("shell gate test runs on POSIX runners")
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is not available")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    node = bin_dir / "node"
    node.write_text(
        "#!/bin/sh\n"
        "case \"$*\" in\n"
        "  *'.version'*) printf '%s\\n' \"$FAKE_VERSION\" ;;\n"
        "  *'.name'*) printf '%s\\n' \"mycelium-db\" ;;\n"
        "  *) echo \"unexpected node call: $*\" >&2; exit 2 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    node.chmod(0o755)
    curl = bin_dir / "curl"
    curl.write_text(
        "#!/bin/sh\n"
        "url=\"\"\n"
        "for arg in \"$@\"; do\n"
        "  case \"$arg\" in http://*|https://*) url=\"$arg\" ;; esac\n"
        "done\n"
        "printf '%s\\n' \"$url\" >> \"$CURL_LOG\"\n"
        "case \"$url\" in\n"
        "  https://registry.npmjs.org/mycelium-db/*|https://pypi.org/pypi/mycelium-db/*|https://pypi.org/pypi/mycelium-db-native/*|https://crates.io/api/v1/crates/mycelium-db/*) ;;\n"
        "  *) echo \"unexpected curl URL: $url\" >&2; exit 99 ;;\n"
        "esac\n"
        "if [ \"$FAKE_LIVE\" = \"1\" ]; then exit 0; fi\n"
        "exit 22\n",
        encoding="utf-8",
    )
    curl.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["TAG_REF"] = "freebuff/manual-publish"
    env["TAG_TYPE"] = "branch"
    env["EVENT_NAME"] = "workflow_dispatch"
    env["MODE"] = "publish"
    env["GITHUB_OUTPUT"] = str(tmp_path / "github-output")
    env["CURL_LOG"] = str(tmp_path / "curl.log")
    script = _publish_gate_script()

    unpublished = env | {"FAKE_VERSION": "9.9.9", "FAKE_LIVE": "0"}
    result = subprocess.run(
        [bash, "-c", script],
        cwd=tmp_path,
        env=unpublished,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert (
        "refusing - manual publish from freebuff/manual-publish requires 9.9.9 to be live"
        in result.stdout
    )
    assert not (tmp_path / "github-output").exists()
    assert "registry.npmjs.org/mycelium-db/9.9.9" in (
        tmp_path / "curl.log"
    ).read_text(encoding="utf-8")

    (tmp_path / "curl.log").write_text("", encoding="utf-8")
    live = env | {"FAKE_VERSION": "1.2.3", "FAKE_LIVE": "1"}
    result = subprocess.run(
        [bash, "-c", script],
        cwd=tmp_path,
        env=live,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "1.2.3 is already live on all four registries" in result.stdout
    output = (tmp_path / "github-output").read_text(encoding="utf-8")
    assert "version=1.2.3" in output
    assert "tag=v1.2.3" in output
    assert (tmp_path / "curl.log").read_text(encoding="utf-8").splitlines() == [
        "https://registry.npmjs.org/mycelium-db/1.2.3",
        "https://pypi.org/pypi/mycelium-db/1.2.3/json",
        "https://pypi.org/pypi/mycelium-db-native/1.2.3/json",
        "https://crates.io/api/v1/crates/mycelium-db/1.2.3",
    ]


def test_publish_workflow_has_dry_run_mode():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "options: ['publish', 'dry-run', 'verify-only']" in workflow
    assert "npm run check:package" in workflow
    assert "if: inputs.mode != 'dry-run'" in workflow
    assert "if: inputs.mode == 'dry-run' || steps.probe.outputs.skip != 'true'" in workflow
    assert "python3 -m twine check dist/*" in workflow
    assert "smoke install the wheel" in workflow

    release_job = workflow.split("  release:\n", 1)[1].split("  verify:\n", 1)[0]
    assert "inputs.mode != 'verify-only'" in release_job
    assert "inputs.mode != 'dry-run'" in release_job
    assert "github.ref_type == 'tag'" in release_job

    verify_job = workflow.split("  verify:\n", 1)[1]
    assert "inputs.mode != 'dry-run'" in verify_job


def test_dry_run_uses_unprotected_environment_and_plural_wheels():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "inputs.mode == 'dry-run' && 'dry-run' || 'npm'" in workflow
    assert "inputs.mode == 'dry-run' && 'dry-run' || 'pypi'" in workflow
    assert "inputs.mode == 'dry-run' && 'dry-run' || 'crates-io'" in workflow
    assert "name: native-wheels-${{ matrix.os }}" in workflow


def test_manual_release_workflow_has_no_tag_only_verify_job():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    assert "  verify:\n" not in workflow
    assert "startsWith(github.ref, 'refs/tags/v')" not in workflow
    assert "dry_run" not in workflow
    assert "outputs:" not in workflow
    assert "steps.version" not in workflow


def test_phone_publish_script_is_repo_specific():
    script = (ROOT / "scripts/ship-from-download.cjs").read_text(encoding="utf-8")
    assert "const PACKAGE_NAME = 'mycelium-db'" in script
    assert "npm ci" in script
    assert "--omit=dev" in script

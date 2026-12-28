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
    native_job = publish_workflow.split("  publish-pypi-native:\n", 1)[1].split(
        "  publish-crates:\n", 1
    )[0]
    assert "pypa/gh-action-pypi-publish" in native_job
    assert "matrix.os == 'ubuntu-latest'" in native_job
    assert "matrix.os != 'ubuntu-latest'" in native_job
    assert "scripts/pypi_oidc_publish.py" in native_job
    assert "shell: bash" in native_job

    test_workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(
        encoding="utf-8"
    )
    assert "pip install --no-index --find-links dist mycelium-db-native" in test_workflow


def test_ci_cancels_duplicate_push_runs():
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "concurrency:" in workflow
    assert "github.event_name == 'push' && github.sha || github.ref" in workflow
    assert "cancel-in-progress: true" in workflow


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


def test_verify_only_judges_what_the_registries_serve():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    verify_job = workflow.split("  verify:\n", 1)[1]
    assert "inputs.mode == 'verify-only'" in verify_job
    assert "inputs.mode != 'dry-run'" in verify_job
    assert "needs.publish.result == 'success'" in verify_job
    assert "needs.publish.result == 'skipped'" in verify_job
    # the ladder covers what no publisher job can see: the npm tarball as npm
    # serves it, and the release object with its attached assets
    assert "coreforge verify-release --npm" in verify_job
    assert "coreforge verify-release --gh" in verify_job
    assert verify_job.index("verify-release --npm") < verify_job.index(
        "verify-release --gh"
    )
    # the allow-list is derived from the packaged `files` (coreforge#355), so a
    # site and a library declare the same thing: what ships.
    assert "--allow auto" in verify_job
    assert "files" in json.loads((ROOT / "package.json").read_text(encoding="utf-8"))


def test_each_publisher_proves_its_own_registry():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    proofs = {
        "publish-pypi": "coreforge verify-release --pypi dist",
        "publish-pypi-native": "pypi.org/pypi/mycelium-db-native/$V/json",
        "publish-crates": "coreforge verify-release --crates",
    }
    for job, proof in proofs.items():
        block = workflow.split(f"  {job}:\n", 1)[1].split("\n  publish", 1)[0]
        assert proof in block, job
        # a proof asserts what a registry serves, so a dry-run must skip it
        assert "inputs.mode != 'dry-run'" in block, job


def test_the_lane_carries_its_declared_release_properties():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    config = (ROOT / "site.config.js").read_text(encoding="utf-8")
    assert "tagTrigger: true" in config
    # a map, not a switch: crates.io's trusted publisher is registered for
    # `crates-io`, and the lane has to name what the registry has on file
    assert "environments: { crates: 'crates-io' }" in config
    assert "  push:\n    tags: ['v*']\n" in workflow
    assert "concurrency:\n  group: publish-${{ github.ref }}\n  cancel-in-progress: false" in workflow
    for registry in ("npm", "pypi", "crates-io"):
        assert (
            f"name: ${{{{ inputs.mode == 'dry-run' && 'dry-run' || '{registry}' }}}}"
            in workflow
        )
    # a dispatch from a branch no longer has to find the version live on all
    # four registries: that gate was a hand edit, and the render dropped it
    assert "requires $V to be live" not in workflow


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
    # The workflow substitutes this expression before bash sees it; the local
    # harness runs the extracted script directly.
    return "\n".join(script).replace("${{ inputs.mode }}", "publish") + "\n"


def _run_gate(tmp_path, version, ref, event):
    bash = shutil.which("bash")
    # _run_gate executes the extracted workflow step with bash; Windows cannot run it.
    if bash is None or os.name == "nt":
        pytest.skip("the gate script is bash")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    node = bin_dir / "node"
    node.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "{version}"\n', encoding="utf-8")
    node.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    env["TAG_REF"] = ref
    env["EVENT_NAME"] = event
    env["GITHUB_OUTPUT"] = str(tmp_path / "github-output")
    return subprocess.run(
        [bash, "-c", _publish_gate_script()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )


def test_publish_gate_refuses_a_tag_that_disagrees_with_the_version(tmp_path):
    result = _run_gate(tmp_path, "1.2.3", "v1.2.2", "push")
    assert result.returncode == 1
    assert "tag v1.2.2 does not equal the packaged version v1.2.3" in result.stdout
    assert not (tmp_path / "github-output").exists()


def test_publish_gate_accepts_the_matching_tag_and_a_branch_dispatch(tmp_path):
    result = _run_gate(tmp_path, "1.2.3", "v1.2.3", "push")
    assert result.returncode == 0, result.stderr
    output = (tmp_path / "github-output").read_text(encoding="utf-8")
    assert "version=1.2.3" in output
    assert "tag=v1.2.3" in output

    dispatch = _run_gate(tmp_path, "1.2.3", "freebuff/manual-publish", "workflow_dispatch")
    assert dispatch.returncode == 0, dispatch.stderr
    assert "v1.2.3 passes the gate" in dispatch.stdout


def test_publish_workflow_has_dry_run_mode():
    workflow = (ROOT / ".github" / "workflows" / "publish.yml").read_text(
        encoding="utf-8"
    )
    assert "options: ['publish', 'dry-run', 'verify-only']" in workflow
    assert "if: inputs.mode != 'dry-run'" in workflow
    assert "if: inputs.mode == 'dry-run' || steps.probe.outputs.skip != 'true'" in workflow
    assert "twine check dist/*" in workflow
    assert "smoke install the wheel" in workflow

    release_job = workflow.split("  release:\n", 1)[1].split("  verify:\n", 1)[0]
    assert "if: inputs.mode != 'dry-run'" in release_job
    assert "needs: publish" in release_job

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

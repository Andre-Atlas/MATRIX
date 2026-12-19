"""R3 / audit P-3: the default Inspect image is in the default sandbox-image allowlist."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from matrix_server.config import Settings
from matrix_server.sandboxes.inspect_engine import DEFAULT_INSPECT_IMAGE, resolve_inspect_policy
from matrix_server.sandboxes.runner import SandboxPolicyError, allowed_sandbox_images, default_sandbox_image

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    monkeypatch.delenv("MATRIX_SANDBOX_IMAGES", raising=False)
    monkeypatch.delenv("MATRIX_SANDBOX_INSPECT_IMAGE", raising=False)
    from matrix_server.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_default_allowlist_has_the_inspect_image_and_the_docker_default_stays_first():
    assert DEFAULT_INSPECT_IMAGE in Settings().sandbox_images.split(",")
    assert allowed_sandbox_images()[0] == "python:3.12-slim" == default_sandbox_image()
    assert DEFAULT_INSPECT_IMAGE in allowed_sandbox_images()


def test_inspect_policy_resolves_with_the_default_configuration():
    assert resolve_inspect_policy({})["image"] == DEFAULT_INSPECT_IMAGE  # was a 422 with the defaults


def test_other_images_are_still_refused():
    with pytest.raises(SandboxPolicyError, match="allowlist"):
        resolve_inspect_policy({"image": "evil/inspect:latest"})


def test_an_operator_allowlist_without_the_inspect_image_says_how_to_fix_it(monkeypatch):
    monkeypatch.setenv("MATRIX_SANDBOX_IMAGES", "python:3.12-slim")
    with pytest.raises(SandboxPolicyError, match="allowlist") as exc:
        resolve_inspect_policy({})
    assert "MATRIX_SANDBOX_IMAGES" in str(exc.value)


def test_compose_and_env_example_default_to_the_same_allowlist():
    compose = (ROOT / "deploy" / "compose.yaml").read_text()
    m = re.search(r"MATRIX_SANDBOX_IMAGES: \$\{MATRIX_SANDBOX_IMAGES:-([^}]*)\}", compose)
    assert m and m.group(1) == Settings().sandbox_images
    env_example = (ROOT / "deploy" / ".env.example").read_text()
    assert re.search(rf"^MATRIX_SANDBOX_IMAGES={re.escape(Settings().sandbox_images)}$", env_example, re.MULTILINE)

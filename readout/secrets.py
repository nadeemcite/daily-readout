"""Secret resolution: environment variable first, then Google Cloud Secret Manager.

Values are never logged, printed or included in exception messages.
config.yaml holds only env-var names and Secret Manager secret names.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Literal

from .config import load_config, load_dotenv

load_dotenv()

Source = Literal["env", "gsm", "missing"]


class MissingSecret(RuntimeError):
    pass


@dataclass(frozen=True)
class SecretRef:
    key: str
    env: str
    gsm: str


class SecretValue(str):
    """str subclass whose repr never reveals the value."""

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "SecretValue('***')"


def refs() -> dict[str, SecretRef]:
    return {k: SecretRef(k, v["env"], v["gsm"]) for k, v in load_config()["secrets"].items()}


def gcp_project() -> str | None:
    return (
        os.environ.get("READOUT_GCP_PROJECT")
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or load_config().get("gcp_project")
    )


def _from_gsm(name: str) -> str | None:
    project = gcp_project()
    if not project:
        return None
    try:
        from google.cloud import secretmanager  # type: ignore[import-not-found]
    except ImportError:
        return _from_gcloud_cli(name, project)
    client = secretmanager.SecretManagerServiceClient()
    path = f"projects/{project}/secrets/{name}/versions/latest"
    try:
        resp = client.access_secret_version(request={"name": path})
    except Exception:  # noqa: BLE001 - do not leak details; caller treats as missing
        return None
    return resp.payload.data.decode("utf-8")


def _from_gcloud_cli(name: str, project: str) -> str | None:
    """Fallback when the Python client isn't installed. Output is captured, never echoed."""
    gcloud = shutil.which("gcloud")
    if not gcloud:
        return None
    try:
        r = subprocess.run(
            [gcloud, "secrets", "versions", "access", "latest", f"--secret={name}", f"--project={project}"],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.rstrip("\n") if r.returncode == 0 and r.stdout else None


def get_secret(key: str, *, required: bool = True, use_gsm: bool = True) -> SecretValue | None:
    ref = refs().get(key)
    if ref is None:
        raise KeyError(f"unknown secret key: {key}")
    val = os.environ.get(ref.env)
    if not val and use_gsm:
        val = _from_gsm(ref.gsm)
    if val:
        return SecretValue(val)
    if required:
        raise MissingSecret(f"secret '{key}' not found (env {ref.env} / GSM {ref.gsm})")
    return None


def status(use_gsm: bool = False) -> dict[str, Source]:
    """Where each secret would come from. Never returns values."""
    out: dict[str, Source] = {}
    for key, ref in refs().items():
        if os.environ.get(ref.env):
            out[key] = "env"
        elif use_gsm and _from_gsm(ref.gsm):
            out[key] = "gsm"
        else:
            out[key] = "missing"
    return out

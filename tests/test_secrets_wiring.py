import os
import stat
import subprocess
from pathlib import Path

from readout import db, secrets

ROOT = Path(__file__).resolve().parent.parent
FAKE_VALUES = {
    "digital_ocean_db_host": "db.example.test",
    "digital_ocean_db_port": "25060",
    "digital_ocean_db_username": "fakeuser",
    "digital_ocean_db_password": "p@ss/w:rd#SENTINEL",
    "digital-ocean-cred": "-----BEGIN CERTIFICATE-----\nFAKECA\n-----END CERTIFICATE-----",
    "todist_api_key": "TODOIST_SENTINEL",
}


def _fake_gcloud(tmp: Path) -> Path:
    store = tmp / "store"
    store.mkdir()
    for k, v in FAKE_VALUES.items():
        (store / k).write_text(v)
    script = tmp / "gcloud"
    script.write_text(f"""#!/usr/bin/env bash
store="{store}"
if [ "$1 $2 $3" = "secrets versions access" ]; then
  for a in "$@"; do case "$a" in --secret=*) n="${{a#--secret=}}";; esac; done
  cat "$store/$n"; exit $?
elif [ "$1 $2" = "secrets describe" ]; then [ -f "$store/$3" ]; exit $?
elif [ "$1 $2" = "secrets create" ]; then cat > "$store/$3"; exit 0
elif [ "$1 $2 $3" = "secrets versions add" ]; then cat > "$store/$4"; exit 0
fi
exit 1
""")
    script.chmod(0o755)
    return script


def test_deploy_env_never_prints_values(tmp_path):
    gcloud = _fake_gcloud(tmp_path)
    env = dict(os.environ, GCLOUD_BIN=str(gcloud), READOUT_ENV_FILE=str(tmp_path / ".env"),
               READOUT_CA_PATH=str(tmp_path / "ca" / "do-ca.crt"))
    for _ in range(2):  # second run exercises "add new version"
        r = subprocess.run([str(ROOT / "scripts" / "deploy_env.sh")], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        out = r.stdout + r.stderr
        assert "SENTINEL" not in out and "fakeuser" not in out and "postgresql://" not in out
    assert "added new version" in r.stdout
    url = (tmp_path / "store" / "readout_db_url").read_text()
    assert url.startswith("postgresql://fakeuser:p%40ss%2Fw%3Ard%23SENTINEL@db.example.test:25060/readout?")
    assert "sslmode=verify-full" in url
    envf = tmp_path / ".env"
    assert stat.S_IMODE(envf.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "ca" / "do-ca.crt").stat().st_mode) == 0o600
    assert "READOUT_TODOIST_TOKEN='TODOIST_SENTINEL'" in envf.read_text()


def test_sqlite_fallback_when_no_db_url(monkeypatch):
    monkeypatch.setenv("READOUT_DB_URL", "")
    monkeypatch.setattr(secrets, "_from_gsm", lambda name: None)
    assert db.database_url().startswith("sqlite:///")


def test_redact_hides_credentials():
    url = "postgresql://u:p%40ss@h:1/readout"
    msg = db._redact("auth failed for u with p@ss and p%40ss", url)
    assert "p@ss" not in msg and "p%40ss" not in msg


def test_todoist_secret_name():
    assert secrets.refs()["todoist_token"].gsm == "todist_api_key"
    assert secrets.refs()["db_url"].gsm == "readout_db_url"

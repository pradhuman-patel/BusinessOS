from pathlib import Path
from shutil import copyfile

import pytest
from fastapi.testclient import TestClient

from backend import create_app
from test_backend import sample
from test_imports import upload

URL = "/api/backups"


def workspace(path, environment):
    c = TestClient(create_app(path, production=environment == "Production"))
    c.get("/api/setup").raise_for_status()
    profile = sample | dict(start_date="2027-01-01", name=environment)
    c.put("/api/profile", json=profile).raise_for_status()
    return c, profile


@pytest.mark.parametrize("environment", ["Testing", "Production"])
def test_round_trip(tmp_path, environment):
    path = tmp_path / "local.sqlite3"
    c, profile = workspace(path, environment)
    params = dict(source_date="2027-01-01")
    token = upload(c, **params).json()["token"]
    original = upload(c, token=token, **params).json()
    snapshot = c.post(URL, json=dict(environment=environment)).json()
    assert snapshot["kind"] == "manual"
    c.put("/api/profile", json=profile | dict(rooms=75)).raise_for_status()
    target = "/api/imports/" + original["id"]
    c.post(target + "/withdraw", json={"reason": "test correction"}).raise_for_status()
    restore = dict(id=snapshot["id"], confirm=environment)
    assert c.post(URL + "/restore", json=restore | dict(confirm="wrong")).status_code == 409
    saved = c.post(URL + "/restore", json=restore).json()["safety"]
    assert saved["kind"] == "safety"
    assert c.get(target).json()["withdrawn_at"] is None
    assert c.get("/api/setup").json()["profile"]["rooms"] == profile["rooms"]
    c.post(URL + "/restore", json=restore | dict(id=saved["id"])).raise_for_status()
    assert c.get("/api/setup").json()["profile"]["rooms"] == 75
    assert c.get(target).json()["withdrawn_at"]
    assert len(c.get(URL).json()["items"]) == 3


def test_wrong_environment_and_damage(tmp_path):
    a, _ = workspace(tmp_path / "test.db", "Testing")
    b, _ = workspace(tmp_path / "prod.db", "Production")
    snapshot = a.post(URL, json=dict(environment="Testing")).json()["id"]
    source = Path(a.get(URL).json()["folder"]) / snapshot
    dest = Path(b.get(URL).json()["folder"]) / snapshot
    assert not b.get(URL).json()["items"]
    dest.parent.mkdir(parents=True)
    copyfile(source, dest)
    def restore(name):
        return b.post(URL + "/restore", json=dict(id=name, confirm="Production"))
    assert restore("../" + snapshot).status_code == 404
    assert restore(snapshot).status_code == 409
    dest.write_bytes(b"damaged")
    assert restore(snapshot).status_code == 409
    assert b.get("/api/setup").json()["profile"]["name"] == "Production"
    assert len(b.get(URL).json()["items"]) == 1

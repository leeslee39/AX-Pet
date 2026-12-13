"""펫 여러 마리 — 성체가 된 뒤에만 다음 펫을 들이거나 교대할 수 있다."""
import os
import tempfile

os.environ.setdefault("SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "game_pets_test.db"))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api import routes_game  # noqa: E402
from app.db.sql_store import get_session, init_db, User  # noqa: E402
from app.game import catalog, service  # noqa: E402
from app.game.models import Pet  # noqa: E402

init_db()
app = FastAPI()
app.include_router(routes_game.router, prefix="/api/game")
client = TestClient(app)
ADULT = dict(catalog.STAGES)["adult"]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(routes_game, "_load_server_persona", lambda uid: None)
    monkeypatch.setattr(routes_game.settings, "game_admin_key", "test-admin")   # 다른 테스트가 설정을 먼저 불러와도 같게
    monkeypatch.setattr(routes_game, "trace_event", lambda *a, **k: None)


def _user(uid):
    s = get_session()
    if not s.get(User, uid):
        s.add(User(user_id=uid, name="테스트"))
        s.commit()
    s.close()
    client.post(f"/api/game/hatch/{uid}")
    return uid


def _set_level(uid, level, affinity=0):
    s = get_session()
    p = s.get(Pet, uid)
    p.level, p.exp, p.affinity = level, 7, affinity
    s.commit()
    s.close()


def test_next_pet_requires_adult():
    uid = _user("pets-young")
    st = client.get(f"/api/game/state/{uid}").json()
    assert st["can_adopt_next"] is False and st["collection"] == []
    _set_level(uid, ADULT - 1)
    r = client.post(f"/api/game/pets/{uid}/next")
    assert r.status_code == 400 and "성체" in r.json()["detail"]
    assert client.post("/api/game/pets/no-such-user/next").status_code == 404


def test_adult_pet_goes_to_collection_and_new_egg_starts():
    uid = _user("pets-adult")
    first = client.get(f"/api/game/state/{uid}").json()["pet"]["species"]
    _set_level(uid, ADULT, affinity=40)
    assert client.get(f"/api/game/state/{uid}").json()["can_adopt_next"] is True

    st = client.post(f"/api/game/pets/{uid}/next").json()
    assert st["pet"]["species"] != first
    assert (st["pet"]["level"], st["pet"]["stage"], st["pet"]["exp"], st["pet"]["affinity"]) == (1, "egg", 0, 0)
    assert st["pet"]["satiety"] == catalog.START_SATIETY
    assert [(p["species"], p["level"], p["exp"], p["affinity"], p["stage"]) for p in st["collection"]] == [
        (first, ADULT, 7, 40, "adult")]
    assert st["can_adopt_next"] is False            # 새 펫은 아직 알

    # 알 상태에서는 또 들일 수도, 교대할 수도 없다
    assert client.post(f"/api/game/pets/{uid}/next").status_code == 400
    stored_id = st["collection"][0]["pet_id"]
    assert client.post(f"/api/game/pets/{uid}/switch", json={"pet_id": stored_id}).status_code == 400


def test_species_choice_rules():
    uid = _user("pets-species")
    first = client.get(f"/api/game/state/{uid}").json()["pet"]["species"]
    _set_level(uid, ADULT)
    assert client.post(f"/api/game/pets/{uid}/next", json={"species": first}).status_code == 400      # 이미 키운 종
    assert client.post(f"/api/game/pets/{uid}/next", json={"species": "dragon"}).status_code == 400   # 없는 종
    want = next(s for s in catalog.PET_IDS if s != first)
    st = client.post(f"/api/game/pets/{uid}/next", json={"species": want}).json()
    assert st["pet"]["species"] == want


def test_switch_swaps_active_and_stored():
    uid = _user("pets-switch")
    first = client.get(f"/api/game/state/{uid}").json()["pet"]["species"]
    _set_level(uid, ADULT, affinity=55)
    st = client.post(f"/api/game/pets/{uid}/next").json()
    second, stored_id = st["pet"]["species"], st["collection"][0]["pet_id"]
    _set_level(uid, ADULT + 2, affinity=10)                       # 둘째도 성체로

    st = client.post(f"/api/game/pets/{uid}/switch", json={"pet_id": stored_id}).json()
    assert (st["pet"]["species"], st["pet"]["level"], st["pet"]["affinity"]) == (first, ADULT, 55)
    assert [(p["species"], p["level"], p["affinity"]) for p in st["collection"]] == [(second, ADULT + 2, 10)]
    assert client.post(f"/api/game/pets/{uid}/switch", json={"pet_id": 999999}).status_code == 404

    # 남의 보관함 펫으로는 교대할 수 없다
    other = _user("pets-switch-other")
    _set_level(other, ADULT)
    assert client.post(f"/api/game/pets/{other}/switch", json={"pet_id": stored_id}).status_code == 404


def test_all_sixteen_then_no_more():
    uid = _user("pets-all")
    seen = {client.get(f"/api/game/state/{uid}").json()["pet"]["species"]}
    for _ in range(len(catalog.PET_IDS) - 1):
        _set_level(uid, ADULT)
        seen.add(client.post(f"/api/game/pets/{uid}/next").json()["pet"]["species"])
    assert seen == set(catalog.PET_IDS)
    _set_level(uid, ADULT)
    st = client.get(f"/api/game/state/{uid}").json()
    assert st["can_adopt_next"] is False and len(st["collection"]) == 15
    r = client.post(f"/api/game/pets/{uid}/next")
    assert r.status_code == 400 and "다 키웠" in r.json()["detail"]
    s = get_session()
    assert service.available_species(s, uid) == []
    s.close()

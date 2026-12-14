"""게이미피케이션 API 테스트 — 임시 SQLite + 게임 라우터만 띄워 검증한다 (LLM·벡터DB 불필요)."""
import os
import tempfile

os.environ["SQLITE_PATH"] = os.path.join(tempfile.mkdtemp(), "game_test.db")
os.environ["GAME_ADMIN_KEY"] = "test-admin"

from datetime import timedelta  # noqa: E402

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

# 서울시청 근처
LAT, LNG = 37.5665, 126.9780


@pytest.fixture(autouse=True)
def no_server_persona(monkeypatch):
    monkeypatch.setattr(routes_game, "_load_server_persona", lambda uid: None)
    monkeypatch.setattr(routes_game.settings, "game_admin_key", "test-admin")   # 다른 테스트가 설정을 먼저 불러와도 같게
    monkeypatch.setattr(routes_game.settings, "game_osm_enabled", False)  # 테스트에서 Overpass 호출 금지
    monkeypatch.setattr(catalog, "SPAWN_THRESHOLD", -9)  # 날짜와 무관하게 모든 표본에 간식이 생기게
    monkeypatch.setattr(routes_game, "trace_event", lambda *a, **k: None)  # 실제 trace 로그 오염 방지


def _make_user(uid: str) -> str:
    s = get_session()
    if not s.get(User, uid):
        s.add(User(user_id=uid, name="테스트"))
        s.commit()
    s.close()
    return uid


def test_classify_persona_uses_keywords():
    persona = "행동 패턴: 꾸준형\n사회적 성향: 혼자형\n목표 스타일: 즉흥형\n스트레스 대처: 산책으로 해소"
    index, axes = service.classify_persona("u", persona)
    assert axes["consistency"] == {"value": 1, "source": "persona"}
    assert axes["social"] == {"value": 0, "source": "persona"}
    assert axes["planning"] == {"value": 0, "source": "persona"}
    assert axes["energy"] == {"value": 1, "source": "persona"}
    assert catalog.PET_IDS[index] == "wind_hare"  # 1*8 + 0 + 0 + 1 = 9


def test_classify_without_persona_is_deterministic():
    a = service.classify_persona("same-user", None)
    b = service.classify_persona("same-user", None)
    assert a == b
    assert all(v["source"] == "random" for v in a[1].values())


def test_hatch_is_idempotent():
    uid = _make_user("hatch-user")
    r1 = client.post(f"/api/game/hatch/{uid}", json={"persona_text": "작심삼일형, 그룹형, 계획형, 수면으로 회복"})
    assert r1.status_code == 200 and r1.json()["created"] is True
    assert r1.json()["pet"]["species"] == "tea_panda"  # 0 + 4 + 2 + 0 = 6
    r2 = client.post(f"/api/game/hatch/{uid}", json={"persona_text": "꾸준형"})
    assert r2.json()["created"] is False
    assert r2.json()["pet"]["species"] == "tea_panda"


def test_hatch_unknown_user_404():
    assert client.post("/api/game/hatch/nobody").status_code == 404


def test_level_up_carries_over_exp():
    pet = Pet(level=1, exp=0)
    assert service.add_exp(pet, catalog.exp_to_next(1) + catalog.exp_to_next(2) + 7) == 2
    assert (pet.level, pet.exp) == (3, 7)


def test_satiety_decays_over_time():
    now = service.now_kst()
    pet = Pet(satiety=50, satiety_updated_at=now - timedelta(hours=10))
    assert service.current_satiety(pet, now) == pytest.approx(50 - 10 * catalog.SATIETY_DECAY_PER_HOUR)


def test_spots_are_stable_and_claim_requires_proximity():
    uid = _make_user("map-user")
    client.post(f"/api/game/hatch/{uid}")
    spots1 = client.get(f"/api/game/spots/{uid}", params={"lat": LAT, "lng": LNG}).json()["spots"]
    spots2 = client.get(f"/api/game/spots/{uid}", params={"lat": LAT, "lng": LNG}).json()["spots"]
    assert len(spots1) > 100
    assert [s["spot_id"] for s in spots1] == [s["spot_id"] for s in spots2]

    spot = spots1[0]
    far = client.post(f"/api/game/spots/{uid}/claim",
                      json={"spot_id": spot["spot_id"], "lat": spot["lat"] + 0.01, "lng": spot["lng"]})
    assert far.status_code == 400

    ok = client.post(f"/api/game/spots/{uid}/claim",
                     json={"spot_id": spot["spot_id"], "lat": spot["lat"], "lng": spot["lng"]})
    assert ok.status_code == 200
    inv = {i["item_id"]: i["qty"] for i in ok.json()["inventory"]}
    assert inv[spot["item_id"]] == spot["qty"]

    again = client.post(f"/api/game/spots/{uid}/claim",
                        json={"spot_id": spot["spot_id"], "lat": spot["lat"], "lng": spot["lng"]})
    assert again.status_code == 409

    remaining = client.get(f"/api/game/spots/{uid}", params={"lat": LAT, "lng": LNG}).json()["spots"]
    assert spot["spot_id"] not in [s["spot_id"] for s in remaining]


def test_forged_spot_rejected():
    uid = _make_user("forge-user")
    r = client.post(f"/api/game/spots/{uid}/claim",
                    json={"spot_id": "r:2000-01-01:0:0:0", "lat": 0, "lng": 0})
    assert r.status_code == 400


def test_feed_consumes_item_and_raises_stats():
    uid = _make_user("feed-user")
    client.post(f"/api/game/hatch/{uid}")
    s = get_session()
    assert service.grant_daily_reward(s, uid, "coaching") is not None
    assert service.grant_daily_reward(s, uid, "coaching") is None  # 하루 1회
    s.commit()
    s.close()

    before = client.get(f"/api/game/state/{uid}").json()
    assert before["rewards_today"] == ["coaching"]
    r = client.post(f"/api/game/use/{uid}", json={"item_id": "basic_meal"})
    assert r.status_code == 200
    after = r.json()
    assert after["pet"]["satiety"] > before["pet"]["satiety"]
    assert after["pet"]["exp"] == before["pet"]["exp"] + catalog.ITEMS["basic_meal"]["effects"]["exp"]
    assert {i["item_id"]: i["qty"] for i in after["inventory"]}["basic_meal"] == 1


def test_feed_without_item_fails():
    uid = _make_user("empty-user")
    client.post(f"/api/game/hatch/{uid}")
    assert client.post(f"/api/game/use/{uid}", json={"item_id": "treat_premium"}).status_code == 400


def test_sponsored_spot_requires_admin_and_shows_on_map():
    uid = _make_user("ad-user")
    body = {"lat": LAT + 0.001, "lng": LNG, "sponsor": "동네카페", "title": "카페 앞 간식",
            "message": "오늘 아메리카노 10% 할인", "bonus_exp": 30}
    assert client.post("/api/game/sponsored", json=body).status_code == 403
    r = client.post("/api/game/sponsored", json=body, headers={"x-admin-key": "test-admin"})
    assert r.status_code == 200
    spot_id = r.json()["spot_id"]
    spots = client.get(f"/api/game/spots/{uid}", params={"lat": LAT, "lng": LNG}).json()["spots"]
    ad = next(s for s in spots if s["spot_id"] == spot_id)
    assert ad["kind"] == "sponsored" and ad["sponsor"] == "동네카페"


def test_stages_follow_level():
    assert [catalog.stage_of(lv) for lv in (1, 2, 3, 4, 5, 14, 15, 30)] == [
        "egg", "egg", "hatching", "hatching", "baby", "baby", "adult", "adult"]


def test_feeding_reports_stage_up():
    uid = _make_user("stage-user")
    client.post(f"/api/game/hatch/{uid}")
    assert client.get(f"/api/game/state/{uid}").json()["pet"]["stage"] == "egg"
    s = get_session()
    pet = s.get(Pet, uid)
    pet.level, pet.exp = 2, catalog.exp_to_next(2) - 1  # 경험치 1만 더 얻으면 Lv.3(반쯤 부화)
    service.add_item(s, uid, "snack_cookie", 1)
    s.commit()
    s.close()
    r = client.post(f"/api/game/use/{uid}", json={"item_id": "snack_cookie"}).json()
    assert r["stage_up"] == "hatching"
    assert r["pet"]["stage"] == "hatching"


def test_event_snack_is_first_come_for_everyone():
    """운영자가 놓은 이벤트 간식(광고주 없음)은 주황 일반 간식처럼 보이고, 한 명이 가져가면 모두에게서 사라진다."""
    from app.db.sql_store import get_session
    from app.game import service
    s = get_session()
    spot = service.create_sponsored_spot(s, lat=37.4552767, lng=127.1339409, sponsor="", title="AI공학관 간식",
                                         item_id="treat_premium", qty=1)
    s.commit()
    sid = f"s:{spot.id}"
    s.close()
    for uid in ("ev-a", "ev-b"):
        _make_user(uid)
    near = lambda uid: [x for x in client.get(f"/api/game/spots/{uid}?lat=37.4552767&lng=127.1339409").json()["spots"]
                        if x["spot_id"] == sid]
    assert near("ev-a")[0]["kind"] == "event" and near("ev-b")
    r = client.post("/api/game/spots/ev-a/claim", json={"spot_id": sid, "lat": 37.4552767, "lng": 127.1339409})
    assert r.status_code == 200
    r = client.post("/api/game/spots/ev-b/claim", json={"spot_id": sid, "lat": 37.4552767, "lng": 127.1339409})
    assert r.status_code == 409 and "먼저" in r.json()["detail"]
    assert near("ev-a") == [] and near("ev-b") == []

"""게이미피케이션 API — 펫 부화/조회/먹이기, 지도 스팟 조회/수령, 스폰서(광고) 스팟 등록."""
import logging
from datetime import datetime

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.utils.location_log import record_location
from app.config import settings
from app.db.sql_store import get_session, User
from app.game import ad_photos, service, trails, walk
from app.game.models import SponsoredSpot
from app.game.service import GameError
from app.trace.tracer import trace_event

router = APIRouter()
log = logging.getLogger("routes_game")


def _require_user(session, user_id: str) -> None:
    if not session.get(User, user_id):
        raise HTTPException(404, "사용자를 찾을 수 없습니다")


def _state(session, user_id: str) -> dict:
    return {
        "pet": service.pet_to_dict(service.get_pet(session, user_id)),
        "inventory": service.inventory(session, user_id),
        "rewards_today": service.todays_rewards(session, user_id),
        # 다 키운 펫 보관함. 키우는 펫이 성체이고 안 키워 본 종이 남아 있으면 다음 펫을 들일 수 있다.
        "collection": [service.stored_to_dict(p) for p in service.stored_pets(session, user_id)],
        "can_adopt_next": service.is_adult(service.get_pet(session, user_id))
                          and bool(service.available_species(session, user_id)),
    }


def _load_server_persona(user_id: str) -> str | None:
    # 무거운 RAG 의존성은 부화 시에만 불러온다.
    try:
        from app.rag.persona_store import load_persona
        return load_persona(user_id)
    except Exception as e:  # 벡터DB 장애 시에도 부화는 가능해야 한다
        log.warning("persona load 실패 user=%s: %s", user_id, e)
        return None


@router.get("/state/{user_id}")
def get_state(user_id: str):
    """펫 + 인벤토리 + 오늘 받은 일일 보상."""
    session = get_session()
    try:
        _require_user(session, user_id)
        return _state(session, user_id)
    finally:
        session.close()


class HatchBody(BaseModel):
    persona_text: str | None = None  # 서버에 페르소나가 없을 때만 쓰는 폴백


@router.post("/hatch/{user_id}")
def hatch(user_id: str, body: HatchBody | None = None):
    """페르소나 기준으로 16종 중 하나를 부화시킨다. 이미 있으면 기존 펫을 돌려준다."""
    session = get_session()
    try:
        _require_user(session, user_id)
        persona = _load_server_persona(user_id) or (body.persona_text if body else None)
        pet, created = service.hatch_pet(session, user_id, persona)
        session.commit()
        if created:
            trace_event("pet_hatched", user_id=user_id, species=pet.species)
        return {"created": created, **_state(session, user_id)}
    finally:
        session.close()


class NextPetBody(BaseModel):
    species: str | None = None   # 비우면 안 키워 본 종 중 하나 (야생 친구·알 연동 때 지정)


@router.post("/pets/{user_id}/next")
def next_pet(user_id: str, body: NextPetBody | None = None):
    """지금 펫이 성체일 때: 보관함으로 보내고 새 알을 들인다."""
    session = get_session()
    try:
        pet = service.adopt_next_pet(session, user_id, body.species if body else None)
        session.commit()
        trace_event("pet_adopted", user_id=user_id, species=pet.species)
        return _state(session, user_id)
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


class SwitchPetBody(BaseModel):
    pet_id: int


@router.post("/pets/{user_id}/switch")
def switch_pet(user_id: str, body: SwitchPetBody):
    """보관함의 펫과 교대 (지금 펫이 성체일 때만)."""
    session = get_session()
    try:
        service.switch_pet(session, user_id, body.pet_id)
        session.commit()
        return _state(session, user_id)
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


class UseBody(BaseModel):
    item_id: str


@router.post("/use/{user_id}")
def use_item(user_id: str, body: UseBody):
    session = get_session()
    try:
        result = service.use_item(session, user_id, body.item_id)
        session.commit()
        return {**result, **_state(session, user_id)}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


@router.get("/spots/{user_id}")
def get_spots(user_id: str, lat: float, lng: float):
    session = get_session()
    try:
        return {
            "claim_radius_m": settings.game_claim_radius_m,
            "spots": service.nearby_spots(session, user_id, lat, lng),
        }
    finally:
        session.close()


class ClaimBody(BaseModel):
    spot_id: str
    lat: float
    lng: float


@router.post("/spots/{user_id}/claim")
def claim(user_id: str, body: ClaimBody):
    session = get_session()
    try:
        _require_user(session, user_id)
        result = service.claim_spot(session, user_id, body.spot_id, body.lat, body.lng,
                                    settings.game_claim_radius_m)
        session.commit()
        record_location(user_id, body.lat, body.lng, "map")
        trace_event("spot_claimed", user_id=user_id, spot_id=body.spot_id,
                    item=result["spot"]["item_id"])
        return {**result, **_state(session, user_id)}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


class SponsoredBody(BaseModel):
    lat: float
    lng: float
    sponsor: str
    title: str
    message: str | None = None
    item_id: str = "treat_premium"
    qty: int = Field(1, ge=1, le=10)
    bonus_exp: int = Field(0, ge=0, le=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None


@router.post("/sponsored")
def create_sponsored(body: SponsoredBody, x_admin_key: str | None = Header(None)):
    """광고 스팟 등록 (관리자). .env 의 GAME_ADMIN_KEY 가 비어 있으면 비활성."""
    if not settings.game_admin_key or x_admin_key != settings.game_admin_key:
        raise HTTPException(403, "관리자 키가 필요합니다")
    session = get_session()
    try:
        spot = service.create_sponsored_spot(session, **body.model_dump())
        session.commit()
        return {"spot_id": f"s:{spot.id}"}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


@router.post("/sponsored/{spot_id}/photo")
async def upload_sponsored_photo(spot_id: int, image: UploadFile = File(...), credit: str | None = Form(None),
                                 x_admin_key: str | None = Header(None)):
    """광고 장소 사진 올리기 (관리자). 다시 올리면 바뀐다."""
    if not settings.game_admin_key or x_admin_key != settings.game_admin_key:
        raise HTTPException(403, "관리자 키가 필요합니다")
    session = get_session()
    try:
        if not session.get(SponsoredSpot, spot_id):
            raise HTTPException(404, "광고 스팟을 찾을 수 없습니다")
    finally:
        session.close()
    try:
        ad_photos.save_photo(spot_id, await image.read(ad_photos.MAX_BYTES + 1), credit)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"image_url": ad_photos.photo_url(spot_id)}


@router.get("/sponsored/{spot_id}/photo")
def get_sponsored_photo(spot_id: int):
    path = ad_photos.photo_path(spot_id)
    if not path.is_file():
        raise HTTPException(404, "사진이 없습니다")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/sponsored/stats")
def sponsored_stats(days: int = 14, x_admin_key: str | None = Header(None)):
    """광고 스팟별 방문 집계 (관리자)."""
    if not settings.game_admin_key or x_admin_key != settings.game_admin_key:
        raise HTTPException(403, "관리자 키가 필요합니다")
    session = get_session()
    try:
        return {"days": days, "spots": service.sponsored_stats(session, max(1, min(days, 90)))}
    finally:
        session.close()


# ── 산책 코스 · 산책 세션 ────────────────────────────────────────────────
class RouteBody(BaseModel):
    lat: float
    lng: float
    target_m: float | None = None    # 비우면 서버 기본값
    cafes: int | None = None         # 경유하려는 광고 카페 수 (비우면 서버 기본값)


def _walk_state(session, user_id: str) -> dict:
    return {
        "route": walk.route_to_dict(walk.todays_route(session, user_id)),
        "today": walk.today_totals(session, user_id),
    }


@router.get("/walk/{user_id}/route")
def get_route(user_id: str):
    """오늘의 산책 코스(없으면 null)와 오늘 걸은 기록."""
    session = get_session()
    try:
        _require_user(session, user_id)
        return _walk_state(session, user_id)
    finally:
        session.close()


@router.post("/walk/{user_id}/route")
def make_route(user_id: str, body: RouteBody):
    """현재 위치에서 출발해 돌아오는 산책 코스 생성. 처음 가는 지역은 길 정보를 받느라 수십 초 걸릴 수 있다."""
    session = get_session()
    try:
        _require_user(session, user_id)
        route = walk.generate_route(session, user_id, body.lat, body.lng, body.target_m, body.cafes)
        session.commit()
        trace_event("walk_route_created", user_id=user_id, length_m=route["length_m"],
                    cafes=len(route["cafes"]))
        return {"route": route, "today": walk.today_totals(session, user_id)}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


@router.get("/trails/{user_id}")
def get_trails(user_id: str, lat: float, lng: float):
    """주변 산책로 (노이즈로 생김, 모두 공유). pending > 0 이면 만드는 중이니 잠시 뒤 다시 조회."""
    session = get_session()
    try:
        return trails.nearby_trails(session, user_id, lat, lng)
    finally:
        session.close()


class WalkStartBody(BaseModel):
    lat: float
    lng: float
    route_id: int | None = None
    trail_id: str | None = None   # 산책로 근처에서 시작 (route_id 대신)


class WalkTickBody(BaseModel):
    session_id: int
    lat: float
    lng: float


class GameFinishBody(BaseModel):
    play_id: int
    score: int | None = Field(None, ge=0, le=3)   # 앱에서 한 게임의 별 개수. 서버 판정 게임이면 포기로 처리


@router.post("/walk/{user_id}/game/finish")
def walk_game_finish(user_id: str, body: GameFinishBody):
    """미니게임 결과 보고 → 보상."""
    session = get_session()
    try:
        result = walk.finish_game(session, user_id, body.play_id, body.score)
        session.commit()
        trace_event("walk_game", user_id=user_id, game=result["game"], stars=result["stars"],
                    reason=result["reason"])
        return {"result": result, **_state(session, user_id)}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


class WalkEndBody(BaseModel):
    session_id: int
    steps: int | None = Field(None, ge=0)   # 산책 동안의 걸음 수(Health Connect/HealthKit)


@router.post("/walk/{user_id}/start")
def walk_start(user_id: str, body: WalkStartBody):
    session = get_session()
    try:
        _require_user(session, user_id)
        route_id = (trails.enter_trail(session, user_id, body.trail_id, body.lat, body.lng).id
                    if body.trail_id else body.route_id)
        s = walk.start_walk(session, user_id, body.lat, body.lng, route_id)
        session.commit()
        record_location(user_id, body.lat, body.lng, "walk")
        state = _walk_state(session, user_id)
        if route_id is not None:      # 오늘 코스가 여럿이면 지금 걷는 것을 돌려준다
            state["route"] = walk.route_to_dict(session.get(walk.WalkRoute, route_id))
        return {"session": walk.session_to_dict(s), **state}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


@router.post("/walk/{user_id}/tick")
def walk_tick(user_id: str, body: WalkTickBody):
    """산책 중 위치 보고 (10~30초 간격 권장). 걸은 만큼 경험치·친밀도를 지급한다."""
    session = get_session()
    try:
        result = walk.tick_walk(session, user_id, body.session_id, body.lat, body.lng)
        session.commit()
        record_location(user_id, body.lat, body.lng, "walk")
        s = session.get(walk.WalkSession, body.session_id)
        return {**result, "session": walk.session_to_dict(s),
                "pet": service.pet_to_dict(service.get_pet(session, user_id)),
                "inventory": service.inventory(session, user_id) if result["events"] or result["games"] else None}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()


@router.post("/walk/{user_id}/end")
def walk_end(user_id: str, body: WalkEndBody):
    session = get_session()
    try:
        s = walk.end_walk(session, user_id, body.session_id, body.steps)
        session.commit()
        trace_event("walk_ended", user_id=user_id, dist_m=round(s.dist_m or 0),
                    on_route_m=round(s.on_route_m or 0), exp=s.exp_given, suspicious=bool(s.suspicious))
        return {"session": walk.session_to_dict(s), **_walk_state(session, user_id), **_state(session, user_id)}
    except GameError as e:
        session.rollback()
        raise HTTPException(e.status, str(e))
    finally:
        session.close()

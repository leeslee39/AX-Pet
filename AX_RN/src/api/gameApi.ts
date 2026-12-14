import { apiFetch } from './auth';
import type { PetStage } from '../game/stages';

export type PetState = {
  species: string;
  name: string;
  trait: string;
  level: number;
  stage: PetStage;
  exp: number;
  exp_to_next: number;
  affinity: number;
  satiety: number;
  hatched_at: string | null;
};

export type ItemEffects = Partial<Record<'satiety' | 'exp' | 'affinity', number>>;

export type InventoryEntry = {
  item_id: string;
  qty: number;
  name: string;
  kind: 'food' | 'snack' | 'boost' | 'toy';
  effects: ItemEffects;
};

// 다 키운 펫 보관함 (성체만)
export type StoredPet = Omit<PetState, 'exp_to_next'> & { pet_id: number };

export type GameState = {
  pet: PetState | null;
  inventory: InventoryEntry[];
  rewards_today: string[];
  collection: StoredPet[];
  can_adopt_next: boolean; // 지금 펫이 성체이고 안 키워 본 종이 남아 있음
};

export type MapSpot = {
  spot_id: string;
  kind: 'random' | 'sponsored' | 'event'; // event: 운영자가 직접 놓은 간식 (일반 간식처럼 보인다)
  lat: number;
  lng: number;
  item_id: string;
  qty: number;
  bonus_exp: number;
  title: string;
  sponsor: string | null; // 광고 장소 이름
  message: string | null;
  image_url: string | null; // 광고 장소 사진
  image_credit: string | null; // 사진 출처 표시 (자유 이용 사진)
  distance_m: number;
};

export type SpotsResponse = { claim_radius_m: number; spots: MapSpot[] };

export class GameApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const request = async <T>(path: string, init?: RequestInit): Promise<T> => {
  const res = await apiFetch(`/api/game${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = `요청 실패 (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === 'string') detail = body.detail;
    } catch {
      // 본문 없음
    }
    throw new GameApiError(detail, res.status);
  }
  return res.json() as Promise<T>;
};

export const getGameState = (userId: string) => request<GameState>(`/state/${userId}`);

export const hatchPet = (userId: string, personaText: string | null) =>
  request<GameState & { created: boolean }>(`/hatch/${userId}`, {
    method: 'POST',
    body: JSON.stringify({ persona_text: personaText }),
  });

export const useItem = (userId: string, itemId: string) =>
  request<GameState & { applied: ItemEffects; level_ups: number; stage_up: PetStage | null }>(`/use/${userId}`, {
    method: 'POST',
    body: JSON.stringify({ item_id: itemId }),
  });

// ── 펫 여러 마리 ──
export const adoptNextPet = (userId: string) =>
  request<GameState>(`/pets/${userId}/next`, { method: 'POST', body: JSON.stringify({}) });

export const switchPet = (userId: string, petId: number) =>
  request<GameState>(`/pets/${userId}/switch`, { method: 'POST', body: JSON.stringify({ pet_id: petId }) });

export const getSpots = (userId: string, lat: number, lng: number) =>
  request<SpotsResponse>(`/spots/${userId}?lat=${lat}&lng=${lng}`);

export const claimSpot = (userId: string, spotId: string, lat: number, lng: number) =>
  request<GameState & { spot: MapSpot; level_ups: number; stage_up: PetStage | null }>(`/spots/${userId}/claim`, {
    method: 'POST',
    body: JSON.stringify({ spot_id: spotId, lat, lng }),
  });

// ── 산책 코스 · 산책 세션 · 미니게임 ──
export type RouteEvent = { idx: number; lat: number; lng: number; done: boolean };

// 노이즈로 매일 새로 생기는 산책로 — 모두가 같은 길을 본다. 내가 오늘 걸은 길은 빠진다.
export type Trail = {
  trail_id: string;
  length_m: number;
  polyline: [number, number][];
  distance_m: number;
  events: RouteEvent[];
};

export type TrailsResponse = { trails: Trail[]; pending: number; start_radius_m: number; exp_multiplier: number };

// 지금 걷는 산책로 (시작하면 서버가 내 코스로 만들어 준다)
export type WalkRoute = {
  route_id: number;
  trail_id: string | null;
  target_m: number;
  length_m: number;
  polyline: [number, number][];
  cafes: { spot_id: string; title: string; sponsor: string; lat: number; lng: number; item_id: string }[];
  events: RouteEvent[];
  exp_multiplier: number;
  tolerance_m: number;
};

export type WalkTotals = { dist_m: number; on_route_m: number; walk_min: number; exp: number; affinity: number };

export type WalkSession = {
  session_id: number;
  route_id: number | null;
  active: boolean;
  dist_m: number;
  on_route_m: number;
  walk_min: number;
  exp: number;
  affinity: number;
  started_at: string;
  ended_at: string | null;
};

export type WalkState = { route: WalkRoute | null; today: WalkTotals };

type EventReward = { item_id: string | null; qty: number; exp: number; affinity: number };

export type InstantEvent = { type: 'instant'; idx: number; kind: string; title: string; message: string } & EventReward;

export type GameId = 'dash' | 'hide' | 'rhythm' | 'freeze' | 'fetch' | 'catch';

export type GameOffer = {
  type: 'minigame';
  idx: number;
  play_id: number;
  game: GameId;
  title: string;
  message: string;
  limit_s: number; // 제안받은 순간부터 잰다
  needs_stop: boolean;
} & EventReward;

export type GameResult = {
  play_id: number;
  game: GameId;
  title: string;
  stars: number;
  reason: 'done' | 'timeout' | 'gave_up' | 'abandoned';
} & EventReward;

export type TickResponse = {
  credited_m: number;
  on_route: boolean;
  exp_gained: number;
  affinity_gained: number;
  level_ups: number;
  stage_up: PetStage | null;
  skipped: 'still' | 'gap' | 'too_fast' | null;
  events: (InstantEvent | GameOffer)[];
  games: GameResult[];
  session: WalkSession;
  pet: PetState | null;
  inventory: InventoryEntry[] | null;
};

export const getWalkState = (userId: string) => request<WalkState>(`/walk/${userId}/route`);

// 처음 가는 지역은 서버가 만드는 데 수십 초 걸린다 — pending 이 0이 될 때까지 다시 조회한다.
export const getTrails = (userId: string, lat: number, lng: number) =>
  request<TrailsResponse>(`/trails/${userId}?lat=${lat}&lng=${lng}`);

export const startWalk = (userId: string, lat: number, lng: number, trailId: string | null) =>
  request<WalkState & { session: WalkSession }>(`/walk/${userId}/start`, {
    method: 'POST',
    body: JSON.stringify({ lat, lng, trail_id: trailId }),
  });

export const tickWalk = (userId: string, sessionId: number, lat: number, lng: number) =>
  request<TickResponse>(`/walk/${userId}/tick`, {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId, lat, lng }),
  });

export const endWalk = (userId: string, sessionId: number, steps: number | null) =>
  request<GameState & WalkState & { session: WalkSession }>(`/walk/${userId}/end`, {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId, steps }),
  });

export const finishMiniGame = (userId: string, playId: number, score: number | null) =>
  request<GameState & { result: GameResult }>(`/walk/${userId}/game/finish`, {
    method: 'POST',
    body: JSON.stringify({ play_id: playId, score }),
  });

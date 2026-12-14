import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { getSpots, getTrails, type MapSpot, type SpotsResponse, type Trail, type TrailsResponse } from '../api/gameApi';
import type { LatLng } from './geo';

// 지도에 보이는 곳의 간식·산책로를 실시간으로 불러온다.
//
// 지도를 칸(타일)으로 나누고, 화면에 들어온 칸을 가운데부터 차례로 서버에 묻는다.
// 응답이 오는 칸부터 바로 지도에 더해지므로 지도를 움직이면 핀과 길이 흘러들어오듯 채워진다.
// 한 번 받은 칸은 잠시 저장해 두고, 오래되면 다시 묻는다. 내 위치 주변은 화면과 상관없이 늘 받아 둔다
// (산책로 근처에서 저절로 산책을 시작하려면 필요하다).

export type Region = { latitude: number; longitude: number; latitudeDelta: number; longitudeDelta: number };

type Grid = { lat: number; lng: number; ttl: number; max: number };
// 서버는 요청 지점 둘레 약 1.1km(간식)·반경 1.1km(산책로)를 돌려준다 — 칸이 그 안에 들어가게 잡는다
const SPOT_GRID: Grid = { lat: 0.008, lng: 0.01, ttl: 90_000, max: 12 };
const TRAIL_GRID: Grid = { lat: 0.012, lng: 0.015, ttl: 300_000, max: 9 };
const PENDING_RETRY_MS = 6000; // 서버가 산책로를 만드는 중인 칸은 이만큼 뒤 다시
const MAX_INFLIGHT = 4;
const THROTTLE_MS = 350; // 지도를 끄는 동안 이 간격으로만 새 칸을 찾는다
const USER_SPAN = 0.006; // 내 위치 주변으로 늘 받아 둘 범위
// 기억해 두는 칸 수 — 넘치면 지도가 멈췄을 때 화면에서 먼 칸부터 버린다 (핀 수를 묶어 둔다)
const KEEP_SPOT_TILES = 16;
const KEEP_TRAIL_TILES = 12;
const BUMP_MS = 400; // 응답이 몰려 와도 지도 갱신은 이 간격으로만

type Tile<T> = { data: T; at: number };
type Kind = 'spot' | 'trail';

// 화면 안의 칸 — 가운데부터. 많이 축소해도 가운데 근처 칸만 센다(전부 세면 앱이 멈춘다).
const tilesIn = (r: Region, g: Grid): { keys: { key: string; center: LatLng; d: number }[]; tooMany: boolean } => {
  const i0 = Math.floor((r.latitude - r.latitudeDelta / 2) / g.lat);
  const i1 = Math.floor((r.latitude + r.latitudeDelta / 2) / g.lat);
  const j0 = Math.floor((r.longitude - r.longitudeDelta / 2) / g.lng);
  const j1 = Math.floor((r.longitude + r.longitudeDelta / 2) / g.lng);
  const tooMany = (i1 - i0 + 1) * (j1 - j0 + 1) > g.max;
  const ci = Math.floor(r.latitude / g.lat);
  const cj = Math.floor(r.longitude / g.lng);
  const k = Math.ceil(Math.sqrt(g.max) / 2);
  const keys = [];
  for (let i = Math.max(i0, ci - k); i <= Math.min(i1, ci + k); i++) {
    for (let j = Math.max(j0, cj - k); j <= Math.min(j1, cj + k); j++) {
      const center = { lat: (i + 0.5) * g.lat, lng: (j + 0.5) * g.lng };
      const d = Math.hypot((center.lat - r.latitude) / g.lat, (center.lng - r.longitude) / g.lng);
      keys.push({ key: `${i}:${j}`, center, d });
    }
  }
  keys.sort((a, b) => a.d - b.d);
  return { keys: keys.slice(0, g.max), tooMany };
};

// 칸이 너무 많으면 화면 가운데에서 먼 칸부터 버린다. 내 위치 주변 칸은 남긴다. 버린 칸 수를 돌려준다.
function evict<T>(tiles: Map<string, Tile<T>>, g: Grid, r: Region, keep: number, user: Region | null): number {
  if (tiles.size <= keep) return 0;
  const mine = new Set(user ? tilesIn(user, g).keys.map((t) => t.key) : []);
  const far = [...tiles.keys()]
    .filter((k) => !mine.has(k))
    .map((k) => {
      const [i, j] = k.split(':').map(Number);
      return { k, d: Math.hypot((i + 0.5) * g.lat - r.latitude, ((j + 0.5) * g.lng - r.longitude) * (g.lat / g.lng)) };
    })
    .sort((a, b) => b.d - a.d);
  let removed = 0;
  for (const { k } of far) {
    if (tiles.size <= keep) break;
    tiles.delete(k);
    removed++;
  }
  return removed;
}

export function useMapFeed(userId: string, active: boolean) {
  const spotTiles = useRef(new Map<string, Tile<SpotsResponse>>());
  const trailTiles = useRef(new Map<string, Tile<TrailsResponse>>());
  const inflight = useRef(new Set<string>());
  const claimed = useRef(new Set<string>());
  // 새 응답에서 빠진 산책로(오늘 다 걸었거나 날이 바뀜) — 다른 칸의 옛 응답에 남아 있어도 숨긴다
  const dropped = useRef(new Set<string>());
  const view = useRef<Region | null>(null);
  const user = useRef<Region | null>(null);
  const lastPump = useRef(0);
  const retryTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const activeRef = useRef(active);
  activeRef.current = active;

  const [version, setVersion] = useState(0);
  const [loading, setLoading] = useState(false);
  const [zoomedOut, setZoomedOut] = useState(false);
  const bumpTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // 응답이 올 때마다 바로 다시 그리지 않고 모아서 — 마커가 한꺼번에 자주 바뀌면 지도가 불안정하다
  const bump = () => {
    if (bumpTimer.current) return;
    bumpTimer.current = setTimeout(() => {
      bumpTimer.current = undefined;
      setVersion((v) => v + 1);
    }, BUMP_MS);
  };

  // 지금 필요한 칸 중 아직 없거나 오래된 칸을 가까운 것부터 요청한다
  const pump = useCallback(() => {
    if (!userId || !activeRef.current) return;
    lastPump.current = Date.now();
    const now = Date.now();
    let tooMany = false;
    const wanted: { kind: Kind; key: string; center: LatLng }[] = [];
    for (const [kind, grid, tiles] of [
      ['spot', SPOT_GRID, spotTiles.current],
      ['trail', TRAIL_GRID, trailTiles.current],
    ] as const) {
      const seen = new Set<string>();
      // 내 위치 주변이 먼저 — 그다음 화면 가운데부터
      for (const r of [user.current, view.current]) {
        if (!r) continue;
        const { keys, tooMany: many } = tilesIn(r, grid);
        if (r === view.current && many) tooMany = true;
        for (const t of keys) {
          if (seen.has(t.key)) continue;
          seen.add(t.key);
          const have = tiles.get(t.key) as Tile<SpotsResponse | TrailsResponse> | undefined;
          const pending = kind === 'trail' && !!have && (have.data as TrailsResponse).pending > 0;
          const stale = !have || now - have.at > (pending ? PENDING_RETRY_MS : grid.ttl);
          if (stale && !inflight.current.has(`${kind}/${t.key}`)) wanted.push({ kind, key: t.key, center: t.center });
        }
      }
    }
    setZoomedOut(tooMany);

    for (const w of wanted) {
      if (inflight.current.size >= MAX_INFLIGHT) break;
      const id = `${w.kind}/${w.key}`;
      inflight.current.add(id);
      setLoading(true);
      const req =
        w.kind === 'spot'
          ? getSpots(userId, w.center.lat, w.center.lng).then((data) => spotTiles.current.set(w.key, { data, at: Date.now() }))
          : getTrails(userId, w.center.lat, w.center.lng).then((data) => {
              const before = trailTiles.current.get(w.key);
              const now = new Set(data.trails.map((t) => t.trail_id));
              before?.data.trails.forEach((t) => !now.has(t.trail_id) && dropped.current.add(t.trail_id));
              now.forEach((id) => dropped.current.delete(id));
              trailTiles.current.set(w.key, { data, at: Date.now() });
            });
      req
        .then(bump)
        .catch((e) => console.log(`[mapFeed] ${id} 실패:`, e))
        .finally(() => {
          inflight.current.delete(id);
          setLoading(inflight.current.size > 0);
          pump(); // 다음 칸 이어서
        });
    }

    // 만드는 중인 산책로가 있으면 잠시 뒤 다시 확인
    clearTimeout(retryTimer.current);
    const anyPending = [...trailTiles.current.values()].some((t) => t.data.pending > 0);
    if (anyPending) retryTimer.current = setTimeout(pump, PENDING_RETRY_MS + 100);
  }, [userId]);

  useEffect(() => {
    if (active) pump();
    return () => clearTimeout(retryTimer.current);
  }, [active, pump]);

  // 지도가 움직이는 동안(끄는 중) — 일정 간격으로만
  const onRegionChange = useCallback(
    (r: Region) => {
      view.current = r;
      if (Date.now() - lastPump.current > THROTTLE_MS) pump();
    },
    [pump],
  );

  // 지도가 멈췄을 때 — 바로
  const onRegionChangeComplete = useCallback(
    (r: Region) => {
      view.current = r;
      // 멈췄을 때만 먼 칸을 버린다 — 지도를 끄는 중에 핀을 지우면 지도 라이브러리가 죽을 수 있다
      const gone =
        evict(spotTiles.current, SPOT_GRID, r, KEEP_SPOT_TILES, user.current) +
        evict(trailTiles.current, TRAIL_GRID, r, KEEP_TRAIL_TILES, user.current);
      if (gone > 0) bump();
      pump();
    },
    [pump],
  );

  const setUserLocation = useCallback(
    (c: LatLng) => {
      const prev = user.current;
      user.current = { latitude: c.lat, longitude: c.lng, latitudeDelta: USER_SPAN, longitudeDelta: USER_SPAN };
      // 처음이거나 칸 경계를 넘을 만큼 움직였을 때만
      if (!prev || Math.abs(prev.latitude - c.lat) > SPOT_GRID.lat / 4 || Math.abs(prev.longitude - c.lng) > SPOT_GRID.lng / 4) pump();
    },
    [pump],
  );

  // 산책을 마쳤거나 산책로가 바뀌었을 때 — 산책로를 모두 새로 받는다
  const refreshTrails = useCallback(() => {
    for (const t of trailTiles.current.values()) t.at = 0;
    pump();
  }, [pump]);

  const removeSpot = useCallback((spotId: string) => {
    claimed.current.add(spotId);
    bump();
  }, []);

  const spots = useMemo(() => {
    const byId = new Map<string, MapSpot>();
    for (const t of spotTiles.current.values()) for (const s of t.data.spots) if (!claimed.current.has(s.spot_id)) byId.set(s.spot_id, s);
    // 핀 목록은 데이터가 바뀔 때만 바뀐다 (지도를 움직이는 것만으로는 그대로) — 칸 수로 개수를 묶는다
    return [...byId.values()];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version]);

  const trails = useMemo(() => {
    const byId = new Map<string, { trail: Trail; at: number }>();
    for (const t of trailTiles.current.values()) {
      for (const tr of t.data.trails) {
        const cur = byId.get(tr.trail_id);
        if (!cur || cur.at < t.at) byId.set(tr.trail_id, { trail: tr, at: t.at }); // 더 최근에 받은 것(이벤트 진행)이 이긴다
      }
    }
    return [...byId.values()].map((v) => v.trail).filter((t) => !dropped.current.has(t.trail_id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version]);

  const sample = spotTiles.current.values().next().value as Tile<SpotsResponse> | undefined;
  const trailSample = trailTiles.current.values().next().value as Tile<TrailsResponse> | undefined;
  const userTrailsReady = (() => {
    if (!user.current) return false;
    return tilesIn(user.current, TRAIL_GRID).keys.every((k) => {
      const t = trailTiles.current.get(k.key);
      return t && t.data.pending === 0;
    });
  })();

  return {
    spots,
    trails,
    claimRadius: sample?.data.claim_radius_m ?? 60,
    startRadius: trailSample?.data.start_radius_m ?? 30,
    multiplier: trailSample?.data.exp_multiplier ?? 5,
    trailsPending: !userTrailsReady,
    loading,
    zoomedOut,
    onRegionChange,
    onRegionChangeComplete,
    setUserLocation,
    refreshTrails,
    removeSpot,
  };
}

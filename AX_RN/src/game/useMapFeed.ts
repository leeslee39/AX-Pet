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
const MAX_SPOT_PINS = 200;

type Tile<T> = { data: T; at: number };
type Kind = 'spot' | 'trail';

const tilesIn = (r: Region, g: Grid): { key: string; center: LatLng; d: number }[] => {
  const out = [];
  const i0 = Math.floor((r.latitude - r.latitudeDelta / 2) / g.lat);
  const i1 = Math.floor((r.latitude + r.latitudeDelta / 2) / g.lat);
  const j0 = Math.floor((r.longitude - r.longitudeDelta / 2) / g.lng);
  const j1 = Math.floor((r.longitude + r.longitudeDelta / 2) / g.lng);
  for (let i = i0; i <= i1; i++) {
    for (let j = j0; j <= j1; j++) {
      const center = { lat: (i + 0.5) * g.lat, lng: (j + 0.5) * g.lng };
      const d = Math.hypot((center.lat - r.latitude) / g.lat, (center.lng - r.longitude) / g.lng);
      out.push({ key: `${i}:${j}`, center, d });
    }
  }
  return out.sort((a, b) => a.d - b.d);
};

const inRegion = (p: { lat: number; lng: number }, r: Region, pad: number) =>
  Math.abs(p.lat - r.latitude) <= (r.latitudeDelta / 2) * pad && Math.abs(p.lng - r.longitude) <= (r.longitudeDelta / 2) * pad;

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
  const [visible, setVisible] = useState<Region | null>(null);
  const [loading, setLoading] = useState(false);
  const [zoomedOut, setZoomedOut] = useState(false);
  const bump = () => setVersion((v) => v + 1);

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
        const all = tilesIn(r, grid);
        if (r === view.current && all.length > grid.max) tooMany = true;
        for (const t of all.slice(0, grid.max)) {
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
      if (Date.now() - lastPump.current > THROTTLE_MS) {
        setVisible(r); // 끄는 동안에도 새로 들어온 칸의 핀이 바로 보이게
        pump();
      }
    },
    [pump],
  );

  // 지도가 멈췄을 때 — 바로
  const onRegionChangeComplete = useCallback(
    (r: Region) => {
      view.current = r;
      setVisible(r);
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
    let list = [...byId.values()];
    const r = visible ?? view.current;
    if (r) {
      // 화면 근처 것만 그린다 (핀이 너무 많으면 지도가 버벅인다)
      list = list.filter((s) => inRegion(s, r, 1.4) || (user.current && inRegion(s, user.current, 1.5)));
      list.sort((a, b) => Math.hypot(a.lat - r.latitude, a.lng - r.longitude) - Math.hypot(b.lat - r.latitude, b.lng - r.longitude));
    }
    return list.slice(0, MAX_SPOT_PINS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version, visible]);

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
    const keys = tilesIn(user.current, TRAIL_GRID).slice(0, TRAIL_GRID.max);
    return keys.every((k) => {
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

// 산책 엔진 — 위치를 받아 서버에 보고(tick)하고, 결과(경험치·이벤트·미니게임)를 화면에 전달한다.
// 화면을 꺼도 기록되도록 expo-location 백그라운드 태스크로 위치를 받는다. React 밖의 단일 저장소다.
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import { Pedometer } from 'expo-sensors';
import * as TaskManager from 'expo-task-manager';
import { useSyncExternalStore } from 'react';

import {
  endWalk,
  finishMiniGame,
  GameApiError,
  getWalkState,
  startWalk,
  tickWalk,
  type GameOffer,
  type GameResult,
  type InstantEvent,
  type InventoryEntry,
  type PetState,
  type WalkRoute,
  type WalkSession,
  type WalkTotals,
} from '../api/gameApi';
import { distanceToLineM, type LatLng } from './geo';

export const WALK_TASK = 'ax-walk-location';
const STORE_KEY = '@ax_active_walk';
const TICK_EVERY_MS = 10_000; // 서버 권장 10~30초
const MAX_ACCURACY_M = 50; // 이보다 부정확한 위치는 버린다
const STOPPED_MPS = 0.4;
// 위치는 5m 움직여야 새로 온다(distanceInterval). 멈추면 새 위치가 안 와서 '걷던 속도'가 그대로 남는다.
// 그래서 마지막으로 빠르게 움직인 뒤 이만큼 지나면 멈춘 것으로 본다 (1초마다 확인).
const STOP_AFTER_MS = 3000;
// 저절로 끝내기 — 산책로를 벗어났거나 오래 멈춰 있으면 마친다 (배터리 절약)
const AWAY_M = 100;
const AWAY_END_MS = 3 * 60_000;
const IDLE_END_MS = 10 * 60_000;

export type ActiveGame = GameOffer & { offeredAt: number };

export type WalkSnapshot = {
  walking: boolean;
  session: WalkSession | null;
  route: WalkRoute | null;
  today: WalkTotals | null;
  position: LatLng | null;
  stopped: boolean; // 멈춰 서 있는지 (멈춰서 하는 미니게임용)
  onRoute: boolean;
  tooFast: boolean; // 차량으로 보여 인정되지 않는 중
  offline: boolean; // 서버 보고 실패 중
  events: InstantEvent[]; // 아직 보여주지 않은 길 위 이벤트
  game: ActiveGame | null;
  results: GameResult[]; // 아직 보여주지 않은 게임 결과
  summary: WalkSession | null; // 방금 끝난 산책 (요약 화면용)
};

type PetPatch = { pet: PetState | null; inventory: InventoryEntry[] | null };

let snap: WalkSnapshot = {
  walking: false, session: null, route: null, today: null, position: null, stopped: true, onRoute: false,
  tooFast: false, offline: false, events: [], game: null, results: [], summary: null,
};
let userId = '';
let startedAt: Date | null = null;
let lastTickAt = 0;
let ticking = false;
let finishing = false;
let lastNearAt = 0; // 마지막으로 산책로 가까이 있던 때
let lastMovedAt = 0; // 마지막으로 거리가 인정된 때
let lastFastAt = 0; // 마지막으로 걷는 속도 이상으로 움직인 때
let stopTimer: ReturnType<typeof setInterval> | null = null;

function checkStopped() {
  const stopped = Date.now() - lastFastAt >= STOP_AFTER_MS;
  if (stopped !== snap.stopped) set({ stopped });
}

function startStopWatch() {
  if (!stopTimer) stopTimer = setInterval(checkStopped, 1000);
}

function stopStopWatch() {
  if (stopTimer) clearInterval(stopTimer);
  stopTimer = null;
}
const listeners = new Set<() => void>();
const petListeners = new Set<(patch: PetPatch) => void>();

const set = (patch: Partial<WalkSnapshot>) => {
  snap = { ...snap, ...patch };
  listeners.forEach((l) => l());
};

export const useWalk = () =>
  useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    () => snap,
  );

// 걷는 동안 서버가 바꾼 펫·가방을 메인 화면에 알린다.
export const onPetPatch = (fn: (patch: PetPatch) => void) => {
  petListeners.add(fn);
  return () => void petListeners.delete(fn);
};

export const isWalking = () => snap.walking;

async function tick(pos: LatLng) {
  const s = snap.session;
  if (!s || !snap.walking || ticking) return;
  ticking = true;
  lastTickAt = Date.now();
  try {
    const r = await tickWalk(userId, s.session_id, pos.lat, pos.lng);
    if (!snap.walking || snap.session?.session_id !== s.session_id) return;

    if (r.credited_m > 0) lastMovedAt = Date.now();
    const offer = r.events.find((e): e is GameOffer => e.type === 'minigame');
    const instants = r.events.filter((e): e is InstantEvent => e.type === 'instant');
    const doneIdx = new Set(r.events.map((e) => e.idx));
    const current = offer ? { ...offer, offeredAt: Date.now() } : snap.game;
    const ended = current && r.games.some((g) => g.play_id === current.play_id);
    set({
      session: r.session,
      // 움직이지 않았을 때(still)는 코스 위 여부를 알 수 없으니 이전 값을 유지한다
      onRoute: r.skipped === 'still' ? snap.onRoute : r.on_route,
      tooFast: r.skipped === 'too_fast',
      offline: false,
      route:
        snap.route && doneIdx.size
          ? { ...snap.route, events: snap.route.events.map((e) => (doneIdx.has(e.idx) ? { ...e, done: true } : e)) }
          : snap.route,
      events: [...snap.events, ...instants],
      game: ended ? null : current,
      results: [...snap.results, ...r.games],
    });
    petListeners.forEach((l) => l({ pet: r.pet, inventory: r.inventory }));
  } catch (e) {
    if (e instanceof GameApiError && (e.status === 404 || e.status === 409)) {
      await stopTracking(); // 서버에서 이미 끝난 산책 (다른 기기에서 새로 시작한 경우 등)
      set({ walking: false, game: null });
    } else {
      set({ offline: true }); // 다음 위치에서 다시 시도
    }
  } finally {
    ticking = false;
  }
}

function onLocation(loc: Location.LocationObject) {
  if ((loc.coords.accuracy ?? 0) > MAX_ACCURACY_M) return;
  const position = { lat: loc.coords.latitude, lng: loc.coords.longitude };
  const speed = loc.coords.speed ?? 0;   // 모르면 -1
  const now = Date.now();
  if (speed >= STOPPED_MPS) lastFastAt = now;
  set({ position });
  checkStopped();
  if (!snap.walking) return;
  if (!snap.route || distanceToLineM(position, snap.route.polyline) <= AWAY_M) lastNearAt = now;
  if (now - lastNearAt > AWAY_END_MS || now - lastMovedAt > IDLE_END_MS) {
    finishWalk().catch((e) => console.log('[walk] 자동 종료 실패, 다음 위치에서 다시 시도:', e));
  } else if (now - lastTickAt >= TICK_EVERY_MS) {
    void tick(position);
  }
}

// 앱 시작 시점(index.ts)에 등록되어야 백그라운드에서도 불린다.
TaskManager.defineTask<{ locations?: Location.LocationObject[] }>(WALK_TASK, async ({ data, error }) => {
  if (error) {
    console.log('[walk] location task error:', error.message);
    return;
  }
  const latest = data?.locations?.[data.locations.length - 1];
  if (latest) onLocation(latest);
});

async function startTracking() {
  startStopWatch();
  await Location.startLocationUpdatesAsync(WALK_TASK, {
    accuracy: Location.Accuracy.Highest,
    distanceInterval: 5,
    activityType: Location.ActivityType.Fitness,
    pausesUpdatesAutomatically: false,
    showsBackgroundLocationIndicator: true,
    foregroundService: {
      notificationTitle: '산책 중이에요',
      notificationBody: '걸은 거리를 기록하고 있어요.',
      notificationColor: '#FF6B2C',
    },
  });
}

async function stopTracking() {
  stopStopWatch();
  await AsyncStorage.removeItem(STORE_KEY);
  if (await Location.hasStartedLocationUpdatesAsync(WALK_TASK).catch(() => false)) {
    await Location.stopLocationUpdatesAsync(WALK_TASK);
  }
}

// trailId 가 없으면 산책로 없이 걷는 산책
export async function beginWalk(uid: string, at: LatLng, trailId: string | null) {
  userId = uid;
  const res = await startWalk(uid, at.lat, at.lng, trailId);
  startedAt = new Date();
  lastTickAt = lastNearAt = lastMovedAt = Date.now();
  set({
    walking: true, summary: null, session: res.session, route: trailId ? res.route : null, today: res.today, position: at,
    onRoute: false, tooFast: false, offline: false, events: [], game: null, results: [],
  });
  await AsyncStorage.setItem(
    STORE_KEY,
    JSON.stringify({ userId: uid, session: res.session, startedAt: startedAt.toISOString() }),
  );
  await startTracking();
}

export async function finishWalk(): Promise<void> {
  const s = snap.session;
  if (!s || !snap.walking || finishing) return;
  finishing = true;
  try {
    await endSession(s);
  } finally {
    finishing = false;
  }
}

async function endSession(s: WalkSession) {
  if (snap.position) await tick(snap.position); // 마지막 구간까지 반영
  let steps: number | null = null;
  try {
    if (startedAt && (await Pedometer.isAvailableAsync())) {
      steps = (await Pedometer.getStepCountAsync(startedAt, new Date())).steps;
    }
  } catch {
    // 걸음 수는 참고용이라 없어도 된다
  }
  const res = await endWalk(userId, s.session_id, steps);
  await stopTracking();
  set({ walking: false, session: null, route: null, today: res.today, game: null, summary: res.session });
  petListeners.forEach((l) => l({ pet: res.pet, inventory: res.inventory }));
}

export const closeSummary = () => set({ summary: null });
export const setToday = (today: WalkTotals) => set({ today });

// 앱이 다시 켜졌을 때 이어서 기록 중인 산책이 있으면 복구한다.
export async function restoreWalk(uid: string) {
  if (snap.walking) return;
  const raw = await AsyncStorage.getItem(STORE_KEY);
  if (!raw) return;
  const saved = JSON.parse(raw) as { userId: string; session: WalkSession; startedAt: string };
  const running = await Location.hasStartedLocationUpdatesAsync(WALK_TASK).catch(() => false);
  if (saved.userId !== uid || !running) {
    await stopTracking();
    return;
  }
  userId = uid;
  startedAt = new Date(saved.startedAt);
  lastNearAt = lastMovedAt = Date.now();
  startStopWatch();
  const { route } = await getWalkState(uid);
  set({ walking: true, session: saved.session, route: route?.route_id === saved.session.route_id ? route : null });
}

// 미니게임 결과 보고. score=null 은 포기.
export async function reportGame(playId: number, score: number | null) {
  const res = await finishMiniGame(userId, playId, score);
  const patch: Partial<WalkSnapshot> = { results: [...snap.results, res.result] };
  if (snap.game?.play_id === playId) patch.game = null;
  set(patch);
  petListeners.forEach((l) => l({ pet: res.pet, inventory: res.inventory }));
}

// 화면에서만 닫기 (시간이 지나면 서버가 알아서 종료 처리한다)
export const dismissGame = () => set({ game: null });
export const shiftEvent = () => set({ events: snap.events.slice(1) });
export const shiftResult = () => set({ results: snap.results.slice(1) });

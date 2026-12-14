import * as Haptics from 'expo-haptics';
import * as Location from 'expo-location';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import MapView, { Circle, Marker } from 'react-native-maps';

import {
  claimSpot,
  GameApiError,
  getSpots,
  getTrails,
  getWalkState,
  type GameState,
  type MapSpot,
  type Trail,
  type TrailsResponse,
} from '../api/gameApi';
import AdPhoto from '../components/AdPhoto';
import MiniGameHost from '../components/minigames/MiniGameHost';
import PetSprite from '../components/PetSprite';
import TrailLines from '../components/walk/TrailLines';
import TodayWorkout from '../components/TodayWorkout';
import TrailPanel from '../components/walk/TrailPanel';
import WalkHud from '../components/walk/WalkHud';
import WalkMoments from '../components/walk/WalkMoments';
import WalkSummary from '../components/walk/WalkSummary';
import { distanceM, distanceToLineM, type LatLng } from '../game/geo';
import { itemIcon } from '../game/items';
import { stageLabel } from '../game/stages';
import { watchLocation } from '../game/watchLocation';
import { beginWalk, closeSummary, finishWalk, setToday, useWalk } from '../game/walkEngine';
import { stageUpMessage } from './PetScreen';

type Props = {
  userId: string;
  active: boolean; // 탭이 보일 때만 위치 추적
  game: GameState;
  onGameChange: (next: GameState) => void;
  onOpenCoaching: () => void;
};

const SPOT_REFETCH_M = 150;
const TRAIL_REFETCH_M = 300;
const TRAIL_POLL_MS = 6000; // 서버가 산책로를 만드는 동안 다시 조회하는 간격
const LEAVE_M = 60; // 산책로에서 이만큼 떨어져야 '나갔다'고 본다
const MAX_WALK_MPS = 3.4; // 이보다 빠르면 차를 타고 지나가는 것
const START_RETRY_MS = 15_000;

const NO_TRAILS: TrailsResponse = { trails: [], pending: 0, start_radius_m: 30, exp_multiplier: 5 };

const regionAt = (c: LatLng) => ({ latitude: c.lat, longitude: c.lng, latitudeDelta: 0.006, longitudeDelta: 0.006 });

export default function MapScreen({ userId, active, game, onGameChange, onOpenCoaching }: Props) {
  const walk = useWalk();
  const [coords, setCoords] = useState<LatLng | null>(null);
  const [permissionDenied, setPermissionDenied] = useState(false);
  const [spots, setSpots] = useState<MapSpot[]>([]);
  const [radius, setRadius] = useState(60);
  const [selected, setSelected] = useState<MapSpot | null>(null);
  const [claiming, setClaiming] = useState(false);
  const [toast, setToast] = useState<{ title: string; body?: string } | null>(null);
  const [trailInfo, setTrailInfo] = useState<TrailsResponse>(NO_TRAILS);
  const [trailsLoaded, setTrailsLoaded] = useState(false);
  const spotsAt = useRef<LatLng | null>(null);
  const trailsAt = useRef<LatLng | null>(null);
  const speed = useRef(0);
  const leftTrail = useRef<string | null>(null); // 방금 마친 산책로 — 멀어지기 전에는 저절로 다시 시작하지 않는다
  const lastTrail = useRef<string | null>(null);
  const nextStartAt = useRef(0);
  const starting = useRef(false);
  const mapRef = useRef<MapView>(null);
  const centeredAt = useRef<LatLng | null>(null);
  const panned = useRef(false);
  const toastTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

  const showToast = useCallback((title: string, body?: string) => {
    setToast({ title, body });
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), body ? 4000 : 2400);
  }, []);

  const fetchSpots = useCallback(
    async (at: LatLng) => {
      spotsAt.current = at;
      try {
        const res = await getSpots(userId, at.lat, at.lng);
        setSpots(res.spots);
        setRadius(res.claim_radius_m);
      } catch (e) {
        console.log('[MapScreen] spots load 실패:', e);
      }
    },
    [userId],
  );

  const fetchTrails = useCallback(
    async (at: LatLng) => {
      trailsAt.current = at;
      try {
        setTrailInfo(await getTrails(userId, at.lat, at.lng));
        setTrailsLoaded(true);
      } catch (e) {
        console.log('[MapScreen] 산책로 조회 실패:', e);
      }
    },
    [userId],
  );

  // 위치 추적: 탭이 활성일 때만 구독
  useEffect(() => {
    if (!active || !userId) return;
    let stop: (() => void) | undefined;
    let cancelled = false;
    (async () => {
      const { status } = await Location.requestForegroundPermissionsAsync();
      if (status !== 'granted') {
        setPermissionDenied(true);
        return;
      }
      setPermissionDenied(false);
      if (cancelled) return;
      stop = watchLocation((pos) => {
        const next = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        speed.current = pos.coords.speed ?? 0;
        setCoords(next);
        if (!spotsAt.current || distanceM(spotsAt.current, next) > SPOT_REFETCH_M) void fetchSpots(next);
        if (!trailsAt.current || distanceM(trailsAt.current, next) > TRAIL_REFETCH_M) void fetchTrails(next);
      });
    })();
    return () => {
      cancelled = true;
      stop?.();
    };
  }, [active, userId, fetchSpots, fetchTrails]);

  // 서버가 산책로를 만드는 중이면 준비될 때까지 다시 조회
  useEffect(() => {
    if (!active || !trailInfo.pending) return;
    const t = setTimeout(() => trailsAt.current && void fetchTrails(trailsAt.current), TRAIL_POLL_MS);
    return () => clearTimeout(t);
  }, [active, trailInfo, fetchTrails]);

  // 산책이 시작되거나 끝나면 오늘 기록과 산책로 진행을 새로 받는다
  useEffect(() => {
    if (!userId || walk.walking) return;
    leftTrail.current = lastTrail.current;
    lastTrail.current = null;
    getWalkState(userId)
      .then((res) => setToday(res.today))
      .catch((e) => console.log('[MapScreen] 오늘 산책 기록 조회 실패:', e));
    if (trailsAt.current) void fetchTrails(trailsAt.current);
  }, [userId, walk.walking, fetchTrails]);

  // 앱을 켜면 예전 위치가 먼저 올 수 있다 — 지도를 직접 움직이기 전까지는 크게 옮겨진 내 위치를 따라간다
  useEffect(() => {
    if (!coords) return;
    if (!centeredAt.current) centeredAt.current = coords;
    else if (!panned.current && !walk.walking && distanceM(centeredAt.current, coords) > 120) {
      centeredAt.current = coords;
      mapRef.current?.animateToRegion(regionAt(coords));
    }
  }, [coords, walk.walking]);

  const currentTrailId = walk.walking ? walk.route?.trail_id ?? null : null;
  if (currentTrailId) lastTrail.current = currentTrailId;

  // 내 위치에서 가까운 순서의 산책로
  const byDistance = useMemo(
    () =>
      coords
        ? trailInfo.trails
            .map((trail) => ({ trail, distance: distanceToLineM(coords, trail.polyline) }))
            .sort((a, b) => a.distance - b.distance)
        : [],
    [coords, trailInfo],
  );

  // 산책로 근처로 걸어오면 저절로 산책 시작
  useEffect(() => {
    if (!active || !coords) return;
    const left = byDistance.find((t) => t.trail.trail_id === leftTrail.current);
    if (!left || left.distance > LEAVE_M) leftTrail.current = null;

    const target = byDistance.find(
      (t) => t.distance <= trailInfo.start_radius_m && t.trail.trail_id !== leftTrail.current,
    );
    if (!target || target.trail.trail_id === currentTrailId) return;
    // 다른 산책로를 걷는 중이면 그 길에서 충분히 벗어난 뒤에만 갈아탄다
    if (currentTrailId && walk.route && distanceToLineM(coords, walk.route.polyline) <= LEAVE_M) return;
    if (walk.game || speed.current > MAX_WALK_MPS || starting.current || Date.now() < nextStartAt.current) return;

    starting.current = true;
    beginWalk(userId, coords, target.trail.trail_id)
      .then(() => {
        void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        showToast('산책로에 들어왔어요!', '산책을 시작할게요. 이제 화면을 꺼도 기록돼요.');
      })
      .catch((e) => {
        nextStartAt.current = Date.now() + START_RETRY_MS;
        // 자정이 지나 산책로가 바뀌었거나 이미 걸은 길
        if (e instanceof GameApiError && (e.status === 404 || e.status === 409)) void fetchTrails(coords);
        console.log('[MapScreen] 산책 자동 시작 실패:', e);
      })
      .finally(() => {
        starting.current = false;
      });
  }, [active, coords, byDistance, trailInfo.start_radius_m, currentTrailId, walk.route, walk.game, userId, fetchTrails, showToast]);

  const showTrail = (trail: Trail) =>
    mapRef.current?.fitToCoordinates(
      [...trail.polyline, ...(coords ? [[coords.lat, coords.lng]] : [])].map(([latitude, longitude]) => ({ latitude, longitude })),
      { edgePadding: { top: 150, right: 50, bottom: 300, left: 50 }, animated: true },
    );

  // 버튼으로 시작 — trailId 가 없으면 산책로 없이 걷기
  const handleStart = async (trailId: string | null) => {
    if (!coords) return;
    try {
      await beginWalk(userId, coords, trailId);
    } catch (e) {
      showToast(e instanceof Error ? e.message : '산책을 시작하지 못했어요.');
    }
  };

  const handleFinishWalk = async () => {
    try {
      await finishWalk();
    } catch (e) {
      showToast(e instanceof Error ? e.message : '산책을 마치지 못했어요. 다시 눌러 주세요.');
    }
  };

  const selectedDistance = selected && coords ? Math.round(distanceM(coords, selected)) : null;
  const inRange = selectedDistance !== null && selectedDistance <= radius;

  const handleClaim = async () => {
    if (!selected || !coords) return;
    setClaiming(true);
    try {
      const res = await claimSpot(userId, selected.spot_id, coords.lat, coords.lng);
      onGameChange(res);
      setSpots((prev) => prev.filter((s) => s.spot_id !== selected.spot_id));
      const got = `${itemIcon(res.spot.item_id)} ${res.spot.title.replace(/ .*/, '')} ×${res.spot.qty}`;
      const exp = res.spot.bonus_exp ? ` · 경험치 +${res.spot.bonus_exp}` : '';
      const stageMsg = res.stage_up && res.pet ? stageUpMessage(res.stage_up, res.pet.name) : '';
      showToast(
        stageMsg || (res.level_ups > 0 ? `레벨 업! ${got}${exp}` : `획득! ${got}${exp}`),
        res.spot.kind === 'sponsored' ? `${res.spot.sponsor}: ${res.spot.message ?? ''}` : undefined,
      );
      setSelected(null);
    } catch (e) {
      // 공유 간식은 먼저 간 사람 것 — 이미 없어진 핀은 지운다
      if (e instanceof GameApiError && e.status === 409) {
        setSpots((prev) => prev.filter((s) => s.spot_id !== selected.spot_id));
        setSelected(null);
      }
      showToast(e instanceof Error ? e.message : '받지 못했어요.');
    } finally {
      setClaiming(false);
    }
  };

  const recenter = () => {
    if (!coords) return;
    panned.current = false;
    centeredAt.current = coords;
    mapRef.current?.animateToRegion(regionAt(coords));
  };

  if (permissionDenied) {
    return (
      <View style={[styles.container, styles.center]}>
        <Text style={styles.message}>지도를 쓰려면 위치 권한이 필요해요.{'\n'}설정에서 위치 접근을 허용해 주세요.</Text>
      </View>
    );
  }

  if (!coords) {
    return (
      <View style={[styles.container, styles.center]}>
        <ActivityIndicator color="#FF6B2C" />
        <Text style={styles.message}>내 위치를 찾고 있어요…</Text>
      </View>
    );
  }

  return (
    <View style={styles.container}>
      <StatusBar style="dark" />
      <MapView
        ref={mapRef}
        style={StyleSheet.absoluteFill}
        initialRegion={regionAt(coords)}
        onPanDrag={() => (panned.current = true)}
        showsUserLocation
        showsPointsOfInterest={false}
        followsUserLocation={walk.walking}
        onPress={() => setSelected(null)}
      >
        <Circle
          center={{ latitude: coords.lat, longitude: coords.lng }}
          radius={radius}
          strokeColor="rgba(255,107,44,0.5)"
          fillColor="rgba(255,107,44,0.08)"
        />
        <TrailLines trails={trailInfo.trails} />
        {walk.route?.events.map((e) => (
          <Marker
            key={`ev-${walk.route?.route_id}-${e.idx}-${e.done}`}
            coordinate={{ latitude: e.lat, longitude: e.lng }}
            tappable={false}
          >
            <View style={[styles.event, e.done && styles.eventDone]}>
              <Text style={styles.eventText}>{e.done ? '✓' : '?'}</Text>
            </View>
          </Marker>
        ))}
        {spots.map((spot) => (
          <Marker
            key={spot.spot_id}
            coordinate={{ latitude: spot.lat, longitude: spot.lng }}
            onPress={(e) => {
              e.stopPropagation();
              setSelected(spot);
            }}
          >
            {spot.kind === 'sponsored' ? (
              <View style={styles.adPin}>
                <AdPhoto url={spot.image_url} name={spot.sponsor ?? spot.title} itemId={spot.item_id} style={styles.adPinPhoto} small />
                <Text style={styles.adPinName} numberOfLines={1}>{spot.sponsor ?? spot.title}</Text>
              </View>
            ) : (
              <View style={styles.pin}>
                <Text style={styles.pinIcon}>{itemIcon(spot.item_id)}</Text>
              </View>
            )}
          </Marker>
        ))}
      </MapView>

      <View style={styles.topBar}>
        <Text style={styles.topTitle}>{walk.walking ? '산책 중' : '오늘의 산책 지도'}</Text>
        <Text style={styles.topSub}>남은 간식 {spots.length}개 · 반경 {radius}m 안에서 줍기</Text>
        <TodayWorkout userId={userId} active={active} onOpen={onOpenCoaching} />
      </View>

      <View style={styles.bottom} pointerEvents="box-none">
        <View style={styles.bottomRow} pointerEvents="box-none">
          {game.pet ? (
            <View style={styles.petBadge}>
              <View style={styles.badgePet}>
                <PetSprite
                  species={game.pet.species}
                  stage={game.pet.stage}
                  size={72}
                  walking={walk.walking && !walk.stopped}
                  hungry={game.pet.satiety < 30}
                />
              </View>
              <View>
                <Text style={styles.petName}>{game.pet.stage === 'egg' ? '내 알' : game.pet.name}</Text>
                <Text style={styles.petLevel}>
                  Lv.{game.pet.level} {stageLabel(game.pet.stage)} · 포만감 {game.pet.satiety}
                </Text>
              </View>
            </View>
          ) : (
            <View />
          )}
          <TouchableOpacity style={styles.recenter} onPress={recenter} activeOpacity={0.85}>
            <Text style={styles.recenterIcon}>◎</Text>
          </TouchableOpacity>
        </View>

        {walk.walking && <WalkMoments events={walk.events} results={walk.results} />}

        {walk.walking && walk.game && game.pet ? (
          <MiniGameHost
            key={walk.game.play_id}
            game={walk.game}
            stopped={walk.stopped}
            pet={game.pet}
            onError={showToast}
          />
        ) : selected ? (
          <View style={styles.sheet}>
            {selected.kind === 'sponsored' && (
              <>
                <View>
                  <AdPhoto
                    url={selected.image_url}
                    name={selected.sponsor ?? selected.title}
                    itemId={selected.item_id}
                    style={styles.adPhoto}
                  />
                  <Text style={styles.adTag}>광고</Text>
                  {!!selected.image_credit && (
                    <Text style={styles.adCredit} numberOfLines={1}>{selected.image_credit}</Text>
                  )}
                </View>
                <View>
                  <Text style={styles.adName}>{selected.sponsor}</Text>
                  {!!selected.message && <Text style={styles.sheetSub}>{selected.message}</Text>}
                </View>
              </>
            )}
            <View style={styles.sheetRow}>
              <Text style={styles.sheetIcon}>{itemIcon(selected.item_id)}</Text>
              <View style={{ flex: 1 }}>
                <Text style={styles.sheetTitle}>{selected.title}</Text>
                <Text style={styles.sheetSub}>
                  {selected.qty}개{selected.bonus_exp ? ` · 경험치 +${selected.bonus_exp}` : ''} · {selectedDistance}m 거리
                </Text>
                {selected.kind === 'random' && <Text style={styles.sheetSub}>먼저 도착한 사람이 가져가요</Text>}
              </View>
            </View>
            <TouchableOpacity
              style={[styles.claimButton, !inRange && styles.claimDisabled]}
              onPress={handleClaim}
              disabled={!inRange || claiming}
              activeOpacity={0.85}
            >
              {claiming ? (
                <ActivityIndicator color="#FFFFFF" />
              ) : (
                <Text style={styles.claimText}>
                  {inRange ? '줍기' : `${Math.max(0, (selectedDistance ?? 0) - radius)}m 더 가까이 가 주세요`}
                </Text>
              )}
            </TouchableOpacity>
          </View>
        ) : walk.walking ? (
          <WalkHud walk={walk} onFinish={handleFinishWalk} />
        ) : (
          <TrailPanel
            nearest={byDistance[0] ?? null}
            pending={!trailsLoaded || trailInfo.pending > 0}
            startRadius={trailInfo.start_radius_m}
            multiplier={trailInfo.exp_multiplier}
            today={walk.today}
            onShow={showTrail}
            onStart={handleStart}
          />
        )}
      </View>

      <WalkSummary session={walk.summary} pet={game.pet} onClose={closeSummary} />

      {toast && (
        <View style={styles.toast} pointerEvents="none">
          <Text style={styles.toastTitle}>{toast.title}</Text>
          {toast.body && <Text style={styles.toastBody}>{toast.body}</Text>}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFF9F4' },
  center: { alignItems: 'center', justifyContent: 'center', gap: 12, paddingHorizontal: 32 },
  message: { fontSize: 14, color: '#777777', textAlign: 'center', lineHeight: 21 },
  pin: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: '#FFFFFF',
    borderWidth: 2.5,
    borderColor: '#FF6B2C',
    alignItems: 'center',
    justifyContent: 'center',
  },
  adPin: { alignItems: 'center', width: 104 },
  adPinPhoto: { width: 50, height: 50, borderRadius: 25, borderWidth: 3, borderColor: '#7C4DFF' },
  adPinName: {
    marginTop: 2, maxWidth: 104, paddingHorizontal: 7, paddingVertical: 2, borderRadius: 8, overflow: 'hidden',
    backgroundColor: '#7C4DFF', color: '#FFFFFF', fontSize: 11, fontWeight: '700',
  },
  adPhoto: { height: 150, borderRadius: 16 },
  adTag: {
    position: 'absolute', top: 10, left: 10, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 8, overflow: 'hidden',
    backgroundColor: 'rgba(0,0,0,0.55)', color: '#FFFFFF', fontSize: 11, fontWeight: '700',
  },
  adCredit: {
    position: 'absolute', right: 8, bottom: 6, maxWidth: '85%', paddingHorizontal: 6, paddingVertical: 2, borderRadius: 6,
    overflow: 'hidden', backgroundColor: 'rgba(0,0,0,0.45)', color: '#FFFFFF', fontSize: 9,
  },
  adName: { fontSize: 20, fontWeight: '800', color: '#111111' },
  pinIcon: { fontSize: 20 },
  topBar: {
    position: 'absolute',
    top: 56,
    left: 16,
    right: 16,
    backgroundColor: 'rgba(255,255,255,0.95)',
    borderRadius: 18,
    paddingVertical: 12,
    paddingHorizontal: 16,
  },
  topTitle: { fontSize: 16, fontWeight: '800', color: '#111111' },
  topSub: { fontSize: 12, color: '#888888', marginTop: 2 },
  bottom: { position: 'absolute', left: 12, right: 12, bottom: 12, gap: 10 },
  bottomRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-end' },
  badgePet: { marginTop: -11 }, // PetSprite 위쪽의 점프 여백만큼 당긴다
  event: {
    width: 28, height: 28, borderRadius: 14, backgroundColor: '#FFB52E', borderWidth: 2, borderColor: '#FFFFFF',
    alignItems: 'center', justifyContent: 'center',
  },
  eventDone: { backgroundColor: '#C9C2BB' },
  eventText: { fontSize: 14, fontWeight: '900', color: '#FFFFFF' },
  petBadge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: 'rgba(255,255,255,0.95)',
    borderRadius: 32,
    paddingVertical: 4,
    paddingLeft: 4,
    paddingRight: 14,
  },
  petName: { fontSize: 14, fontWeight: '700', color: '#111111' },
  petLevel: { fontSize: 11, color: '#888888' },
  recenter: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: '#FFFFFF',
    alignItems: 'center',
    justifyContent: 'center',
  },
  recenterIcon: { fontSize: 22, color: '#FF6B2C' },
  sheet: {
    backgroundColor: '#FFFFFF',
    borderRadius: 22,
    padding: 18,
    gap: 14,
  },
  sheetRow: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  sheetIcon: { fontSize: 40 },
  sheetTitle: { fontSize: 17, fontWeight: '700', color: '#111111' },
  sheetSub: { fontSize: 13, color: '#888888', marginTop: 2 },
  claimButton: { backgroundColor: '#FF6B2C', borderRadius: 14, paddingVertical: 14, alignItems: 'center' },
  claimDisabled: { backgroundColor: '#D9D2CC' },
  claimText: { fontSize: 15, fontWeight: '700', color: '#FFFFFF' },
  toast: {
    position: 'absolute',
    top: 130,
    left: 24,
    right: 24,
    backgroundColor: 'rgba(17,17,17,0.88)',
    borderRadius: 16,
    padding: 14,
    alignItems: 'center',
    gap: 4,
  },
  toastTitle: { color: '#FFFFFF', fontSize: 15, fontWeight: '700' },
  toastBody: { color: '#DDDDDD', fontSize: 13, textAlign: 'center' },
});

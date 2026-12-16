import * as Location from 'expo-location';
import { apiFetch } from './auth';
import type { ActivityPGHD } from '../health/types';

export const syncPghdToServer = async (
  userId: string,
  activity: ActivityPGHD,
): Promise<void> => {
  await apiFetch(`/api/pghd/sync/${userId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      steps: activity.steps,
      active_minutes: activity.exerciseMinutes,
      sedentary_minutes: 0,
      heart_rate_avg: activity.heartRateAvg ?? null,
      sleep_hours: activity.sleepMinutes != null ? activity.sleepMinutes / 60 : null,
    }),
  });
};

/** 단계별 상태를 서버 로그(journalctl [gps-app])로 보고 — 어디서 끊기는지 추적용. */
const reportGps = (userId: string, stage: string, detail = ''): void => {
  apiFetch(`/api/pghd/gps_debug/${userId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ stage, detail }),
  }).catch(() => {});
};

/** 서버의 gps_request에 응답 — 현재 위치를 취득해 POST /api/pghd/gps 로 전송. */
export const syncCurrentLocationToServer = async (userId: string): Promise<void> => {
  reportGps(userId, 'gps_request 수신');
  try {
    let { status } = await Location.getForegroundPermissionsAsync();
    reportGps(userId, '권한 상태', status);
    if (status !== 'granted') {
      // 미허용이면 요청 팝업을 띄운다(읽기만 하던 기존 동작 → 실제 요청).
      ({ status } = await Location.requestForegroundPermissionsAsync());
      reportGps(userId, '권한 요청 후', status);
      if (status !== 'granted') {
        reportGps(userId, '중단', '위치 권한 거부됨');
        return;
      }
    }
    const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
    reportGps(userId, '위치 취득', `${pos.coords.latitude},${pos.coords.longitude}`);
    const res = await apiFetch(`/api/pghd/gps/${userId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
    });
    reportGps(userId, 'POST 결과', String(res.status));
  } catch (e) {
    reportGps(userId, '예외', String(e));
  }
};

/** 지도가 열려 있는 동안 현재 위치를 서버에 남긴다 — AI 코치의 날씨·근처 공원 도구가 이 위치를 쓴다. */
export const postLocation = async (userId: string, lat: number, lng: number): Promise<void> => {
  await apiFetch(`/api/pghd/gps/${userId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lat, lng, activity_type: 'map' }),
  });
};

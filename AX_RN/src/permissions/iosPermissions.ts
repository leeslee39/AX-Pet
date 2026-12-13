import * as Location from 'expo-location';

import type { PermissionAdapter, PermissionResult } from './types';

const requestLocationPermission = async (): Promise<PermissionResult> => {
  const { status } = await Location.requestForegroundPermissionsAsync();
  if (status === 'granted') return 'granted';
  if (status === 'denied') return 'denied';
  return 'unavailable';
};

// HealthKit은 네이티브 모듈이 필요하므로 Expo Go에서는 unavailable로 처리됩니다.
// 실제 dev build에서는 정상 동작합니다.
const requestHealthPermission = async (): Promise<PermissionResult> => {
  try {
    const { requestHealthKitPermissions } = await import(
      '../health/adapters/iosHealthKitAdapter'
    );
    await requestHealthKitPermissions();
    return 'granted';
  } catch {
    return 'unavailable';
  }
};

export const iosPermissionAdapter: PermissionAdapter = {
  requestLocationPermission,
  requestHealthPermission,
};

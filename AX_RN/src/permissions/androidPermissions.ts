import * as Location from 'expo-location';

import type { PermissionAdapter, PermissionResult } from './types';

const requestLocationPermission = async (): Promise<PermissionResult> => {
  const { status } = await Location.requestForegroundPermissionsAsync();
  if (status === 'granted') return 'granted';
  if (status === 'denied') return 'denied';
  return 'unavailable';
};

const requestHealthPermission = async (): Promise<PermissionResult> => {
  try {
    const {
      getHealthConnectStatus,
      ensureHealthConnectAvailable,
      requestHealthConnectPermissions,
    } = await import('../health/adapters/androidHealthConnectAdapter');
    const status = await getHealthConnectStatus();
    console.log('[HC] SDK status:', status);
    await ensureHealthConnectAvailable();
    console.log('[HC] requesting permissions...');
    await requestHealthConnectPermissions();
    console.log('[HC] done');
    return 'granted';
  } catch (e) {
    console.log('[HC] error:', String(e));
    return 'unavailable';
  }
};

export const androidPermissionAdapter: PermissionAdapter = {
  requestLocationPermission,
  requestHealthPermission,
};

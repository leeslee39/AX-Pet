export type PermissionResult = 'granted' | 'denied' | 'unavailable';

export type PermissionAdapter = {
  requestLocationPermission(): Promise<PermissionResult>;
  requestHealthPermission(): Promise<PermissionResult>;
};

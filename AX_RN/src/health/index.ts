export {
  createMockPghdHealthAdapter,
  generateSevenDayDemoPghd,
  mockPghdHealthAdapter,
} from './adapters/mockPghdHealthAdapter';
export {
  getRecentDaysActivityPghdFromHealthKit,
  getTodayActivityPghdFromHealthKit,
  requestHealthKitPermissions,
} from './adapters/iosHealthKitAdapter';
export {
  ensureHealthConnectAvailable,
  getTodayHealthConnectStepsDebug,
  getTodayActivityPghdFromHealthConnect,
  requestHealthConnectPermissions,
  type HealthConnectStepsDebug,
} from './adapters/androidHealthConnectAdapter';
export type {
  ActivityPGHD,
  PghdAdapterCapabilities,
  PghdHealthAdapter,
  PghdMetricType,
  PghdPermissionStatus,
  PghdPlatformSource,
  PghdReadWindow,
  PghdSample,
} from './types';

export type PghdMetricType = 'steps' | 'heartRate' | 'sleepMinutes';

export type PghdPlatformSource =
  | 'mock'
  | 'ios_healthkit'
  | 'android_health_connect';

export type PghdPermissionStatus = 'granted' | 'denied' | 'unavailable';

export type ActivityPGHD = {
  id: string;
  userId: string;
  source: PghdPlatformSource;
  capturedAt: string;
  periodStart: string;
  periodEnd: string;
  timezone: string;
  steps: number;
  distanceMeters: number;
  activeEnergyKcal: number;
  exerciseMinutes: number;
  workoutDone: boolean;
  heartRateAvg?: number;
  sleepMinutes?: number;
};

export type PghdSample = {
  id: string;
  metricType: PghdMetricType;
  value: number;
  unit: string;
  startedAt: string;
  endedAt: string;
  source: PghdPlatformSource;
};

export type PghdReadWindow = {
  from: Date;
  to: Date;
  metricTypes?: PghdMetricType[];
};

export type PghdAdapterCapabilities = {
  source: PghdPlatformSource;
  supportedMetricTypes: PghdMetricType[];
  isNativeIntegration: boolean;
};

export type PghdHealthAdapter = {
  getCapabilities(): Promise<PghdAdapterCapabilities>;
  requestPermissions(metricTypes?: PghdMetricType[]): Promise<PghdPermissionStatus>;
  generateActivity(): Promise<ActivityPGHD>;
  readSamples(window: PghdReadWindow): Promise<PghdSample[]>;
};

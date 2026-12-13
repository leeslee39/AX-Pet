import { Platform } from 'react-native';
import {
  aggregateRecord,
  getSdkStatus,
  initialize,
  readRecords,
  requestPermission,
  SdkAvailabilityStatus,
} from 'react-native-health-connect';
import type { Permission } from 'react-native-health-connect';

import { registerNoonSync } from '../backgroundTracker';
import type { ActivityPGHD } from '../types';

const fallbackTimezone = 'Asia/Seoul';
const maxDebugPageSize = 5000;
const kstOffsetMs = 9 * 60 * 60 * 1000;
const dayMs = 24 * 60 * 60 * 1000;

const readPermissions: Permission[] = [
  { accessType: 'read', recordType: 'Steps' },
  { accessType: 'read', recordType: 'Distance' },
  { accessType: 'read', recordType: 'ActiveCaloriesBurned' },
  { accessType: 'read', recordType: 'ExerciseSession' },
  { accessType: 'read', recordType: 'HeartRate' },
  { accessType: 'read', recordType: 'SleepSession' },
];
const requiredRecordTypes = new Set([
  'Steps',
  'Distance',
  'ActiveCaloriesBurned',
  'ExerciseSession',
]);

const getTimezone = (): string => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || fallbackTimezone;
  } catch {
    return fallbackTimezone;
  }
};

const getKstDayRange = (date: Date): { start: Date; end: Date } => {
  const kstDate = new Date(date.getTime() + kstOffsetMs);
  const kstMidnightAsUtcMs = Date.UTC(
    kstDate.getUTCFullYear(),
    kstDate.getUTCMonth(),
    kstDate.getUTCDate(),
  );
  const startUtcMs = kstMidnightAsUtcMs - kstOffsetMs;
  return {
    start: new Date(startUtcMs),
    end: new Date(startUtcMs + dayMs - 1),
  };
};

export type HealthConnectStatus = 'available' | 'unavailable' | 'needs_update';

export const getHealthConnectStatus = async (): Promise<HealthConnectStatus> => {
  if (Platform.OS !== 'android') return 'unavailable';
  try {
    const status = await getSdkStatus();
    if (status === SdkAvailabilityStatus.SDK_AVAILABLE) return 'available';
    if (status === SdkAvailabilityStatus.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) return 'needs_update';
    return 'unavailable';
  } catch {
    return 'unavailable';
  }
};

export const ensureHealthConnectAvailable = async (): Promise<void> => {
  if (Platform.OS !== 'android') throw new Error('Android only.');
  const status = await getSdkStatus();
  if (status === SdkAvailabilityStatus.SDK_UNAVAILABLE) {
    throw new Error('Health Connect is not available on this device.');
  }
  if (status === SdkAvailabilityStatus.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) {
    throw new Error('Health Connect requires an update.');
  }
  const initialized = await initialize();
  if (!initialized) throw new Error('Health Connect failed to initialize.');
};

export const requestHealthConnectPermissions = async (): Promise<void> => {
  const grantedPermissions = await requestPermission(readPermissions);
  const missingPermissions = readPermissions.filter(
    permission =>
      !grantedPermissions.some(
        granted =>
          granted.accessType === permission.accessType &&
          granted.recordType === permission.recordType,
      ),
  );
  const missingRequiredPermissions = missingPermissions.filter(permission =>
    requiredRecordTypes.has(permission.recordType),
  );

  if (missingRequiredPermissions.length > 0) {
    throw new Error(
      `Health Connect permissions were not granted: ${missingPermissions
        .map(permission => permission.recordType)
        .join(', ')}`,
    );
  }

  if (missingPermissions.length > 0) {
    console.log(
      '[HC] optional permissions not granted:',
      missingPermissions.map(permission => permission.recordType).join(', '),
    );
  }
};

const readOptionalNumber = async (reader: () => Promise<number>): Promise<number> => {
  try {
    return await reader();
  } catch {
    return 0;
  }
};

const getTimeRangeFilter = (startTime: string, endTime: string) => ({
  operator: 'between' as const,
  startTime,
  endTime,
});

type HealthConnectStepsDebugRecord = {
  startTime: string;
  endTime: string;
  count: number;
  dataOrigin: string | null;
  packageName: string | null;
};

export type HealthConnectStepsDebug = {
  queryStart: string;
  queryEnd: string;
  aggregateSteps: number;
  aggregateDataOrigins: string[];
  rawRecordsCount: number;
  rawRecordsStepsSum: number;
  rawRecords: HealthConnectStepsDebugRecord[];
};

const readStepsAggregate = async (
  timeRangeFilter: ReturnType<typeof getTimeRangeFilter>,
): Promise<{ steps: number; dataOrigins: string[] }> => {
  const result = await aggregateRecord({ recordType: 'Steps', timeRangeFilter });
  return {
    steps: Number(result.COUNT_TOTAL ?? 0),
    dataOrigins: result.dataOrigins ?? [],
  };
};

const readAllStepRecords = async (
  timeRangeFilter: ReturnType<typeof getTimeRangeFilter>,
): Promise<HealthConnectStepsDebugRecord[]> => {
  const records: HealthConnectStepsDebugRecord[] = [];
  let pageToken: string | undefined;
  do {
    const result = await readRecords('Steps', {
      timeRangeFilter,
      ascendingOrder: true,
      pageSize: maxDebugPageSize,
      pageToken,
    });
    result.records.forEach(record => {
      const dataOrigin = record.metadata?.dataOrigin ?? null;
      records.push({
        startTime: record.startTime,
        endTime: record.endTime,
        count: Number(record.count ?? 0),
        dataOrigin,
        packageName: dataOrigin,
      });
    });
    pageToken = result.pageToken;
  } while (pageToken);
  return records;
};

export const getTodayHealthConnectStepsDebug = async (
  periodStart?: string,
  periodEnd?: string,
): Promise<HealthConnectStepsDebug> => {
  const now = new Date();
  const todayRange = getKstDayRange(now);
  const queryStart = periodStart ?? todayRange.start.toISOString();
  const queryEnd = periodEnd ?? todayRange.end.toISOString();
  const timeRangeFilter = getTimeRangeFilter(queryStart, queryEnd);

  await ensureHealthConnectAvailable();
  await requestHealthConnectPermissions();

  const [{ steps: aggregateSteps, dataOrigins }, rawRecords] = await Promise.all([
    readStepsAggregate(timeRangeFilter),
    readAllStepRecords(timeRangeFilter),
  ]);

  return {
    queryStart,
    queryEnd,
    aggregateSteps,
    aggregateDataOrigins: dataOrigins,
    rawRecordsCount: rawRecords.length,
    rawRecordsStepsSum: rawRecords.reduce((sum, record) => sum + record.count, 0),
    rawRecords,
  };
};

export const getTodayActivityPghdFromHealthConnect = async (
  userId: string,
): Promise<ActivityPGHD> => {
  const now = new Date();
  const todayRange = getKstDayRange(now);
  const capturedAt = now.toISOString();
  const periodStart = todayRange.start.toISOString();
  const periodEnd = todayRange.end.toISOString();
  const timeRangeFilter = getTimeRangeFilter(periodStart, periodEnd);

  await ensureHealthConnectAvailable();
  await requestHealthConnectPermissions();

  const steps = await readOptionalNumber(() =>
    readStepsAggregate(timeRangeFilter).then(r => r.steps),
  );

  let distanceMeters = steps * 0.72;
  try {
    const result = await readRecords('Distance', { timeRangeFilter });
    const fromRecord = result.records.reduce(
      (sum, r) => sum + Number((r as any).distance?.inMeters ?? 0), 0,
    );
    if (fromRecord > 0) distanceMeters = fromRecord;
  } catch {}

  let activeEnergyKcal = steps * 0.032;
  try {
    const activeResult = await readRecords('ActiveCaloriesBurned', { timeRangeFilter });
    const active = activeResult.records.reduce(
      (sum, r) => sum + Number((r as any).energy?.inKilocalories ?? 0), 0,
    );
    if (active > 0) { activeEnergyKcal = active; }
  } catch {}
  if (activeEnergyKcal === steps * 0.032) {
    try {
      const totalResult = await readRecords('TotalCaloriesBurned', { timeRangeFilter });
      const total = totalResult.records.reduce(
        (sum, r) => sum + Number((r as any).energy?.inKilocalories ?? 0), 0,
      );
      if (total > 0) activeEnergyKcal = total;
    } catch {}
  }

  const heartRateAvg = await readOptionalNumber(async () => {
    const result = await readRecords('HeartRate', { timeRangeFilter });
    const samples = result.records.flatMap(r => r.samples);
    if (samples.length === 0) return 0;
    return samples.reduce((sum, s) => sum + Number(s.beatsPerMinute), 0) / samples.length;
  });

  const sleepMinutes = await readOptionalNumber(async () => {
    const result = await readRecords('SleepSession', { timeRangeFilter });
    return result.records.reduce((sum, r) => {
      const startMs = new Date(r.startTime).getTime();
      const endMs = new Date(r.endTime).getTime();
      return sum + (endMs - startMs) / 60000;
    }, 0);
  });

  registerNoonSync().catch(() => {});
  const exerciseMinutes = Math.round(steps / 90);

  return {
    id: `activity_android_health_connect_${now.getTime()}`,
    userId,
    source: 'android_health_connect',
    capturedAt,
    periodStart,
    periodEnd,
    timezone: getTimezone(),
    steps: Math.round(steps),
    distanceMeters: Math.round(distanceMeters),
    activeEnergyKcal: Math.round(activeEnergyKcal * 10) / 10,
    exerciseMinutes,
    workoutDone: steps > 0,
    heartRateAvg: heartRateAvg > 0 ? Math.round(heartRateAvg) : undefined,
    sleepMinutes: sleepMinutes > 0 ? Math.round(sleepMinutes) : undefined,
  };
};

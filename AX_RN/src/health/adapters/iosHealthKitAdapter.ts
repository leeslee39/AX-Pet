import {
  requestAuthorization,
  queryStatisticsForQuantity,
  queryQuantitySamples,
  queryCategorySamples,
  CategoryValueSleepAnalysis,
  type QuantityTypeIdentifier,
  type CategoryTypeIdentifier,
} from '@kingstinct/react-native-healthkit';
import type { ActivityPGHD } from '../types';

// react-native-healthkit v14: identifiers are string literals (not enum objects),
// and the API uses named exports with an options object instead of positional args.
const READ_TYPES: (QuantityTypeIdentifier | CategoryTypeIdentifier)[] = [
  'HKQuantityTypeIdentifierStepCount',
  'HKQuantityTypeIdentifierHeartRate',
  'HKQuantityTypeIdentifierDistanceWalkingRunning',
  'HKQuantityTypeIdentifierActiveEnergyBurned',
  'HKQuantityTypeIdentifierAppleExerciseTime',
  'HKCategoryTypeIdentifierSleepAnalysis',
];

export const requestHealthKitPermissions = async (): Promise<void> => {
  await requestAuthorization({ toRead: READ_TYPES });
};

const startOfDay = (date: Date): Date => {
  const d = new Date(date);
  d.setHours(0, 0, 0, 0);
  return d;
};

const endOfDay = (date: Date): Date => {
  const d = new Date(date);
  d.setHours(23, 59, 59, 999);
  return d;
};

const getTimezone = (): string => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Seoul';
  } catch {
    return 'Asia/Seoul';
  }
};

async function fetchDayActivity(userId: string, day: Date): Promise<ActivityPGHD> {
  const from = startOfDay(day);
  const to = endOfDay(day);
  const dateId = from.toISOString().slice(0, 10).replace(/-/g, '');

  // v14: date range is passed via `filter.date`; explicit units keep results deterministic.
  const filter = { date: { startDate: from, endDate: to } };

  const [stepsResult, distResult, energyResult, exerciseResult, hrSamples, sleepSamples] =
    await Promise.allSettled([
      queryStatisticsForQuantity('HKQuantityTypeIdentifierStepCount', ['cumulativeSum'], {
        filter,
        unit: 'count',
      }),
      queryStatisticsForQuantity(
        'HKQuantityTypeIdentifierDistanceWalkingRunning',
        ['cumulativeSum'],
        { filter, unit: 'm' },
      ),
      queryStatisticsForQuantity('HKQuantityTypeIdentifierActiveEnergyBurned', ['cumulativeSum'], {
        filter,
        unit: 'kcal',
      }),
      queryStatisticsForQuantity('HKQuantityTypeIdentifierAppleExerciseTime', ['cumulativeSum'], {
        filter,
        unit: 'min',
      }),
      // limit: 0 fetches all samples in range (required field in v14).
      queryQuantitySamples('HKQuantityTypeIdentifierHeartRate', {
        filter,
        unit: 'count/min',
        limit: 0,
      }),
      queryCategorySamples('HKCategoryTypeIdentifierSleepAnalysis', { filter, limit: 0 }),
    ]);

  const steps =
    stepsResult.status === 'fulfilled'
      ? Math.round(stepsResult.value.sumQuantity?.quantity ?? 0)
      : 0;

  const distanceMeters =
    distResult.status === 'fulfilled'
      ? Math.round(distResult.value.sumQuantity?.quantity ?? 0)
      : 0;

  const activeEnergyKcal =
    energyResult.status === 'fulfilled'
      ? Math.round((energyResult.value.sumQuantity?.quantity ?? 0) * 10) / 10
      : 0;

  const exerciseMinutes =
    exerciseResult.status === 'fulfilled'
      ? Math.round(exerciseResult.value.sumQuantity?.quantity ?? 0)
      : 0;

  // 심박수 평균 (운동 중 제외 — restingHeartRate 대신 전체 샘플 평균)
  const hrValues =
    hrSamples.status === 'fulfilled'
      ? hrSamples.value.map((s) => s.quantity)
      : [];
  const heartRateAvg =
    hrValues.length > 0
      ? Math.round(hrValues.reduce((a, b) => a + b, 0) / hrValues.length)
      : 0;

  // 수면: asleepUnspecified, asleepCore, asleepDeep, asleepREM 합산 (분)
  const asleepValues: number[] = [
    CategoryValueSleepAnalysis.asleepUnspecified,
    CategoryValueSleepAnalysis.asleepCore,
    CategoryValueSleepAnalysis.asleepDeep,
    CategoryValueSleepAnalysis.asleepREM,
  ];
  const sleepMs =
    sleepSamples.status === 'fulfilled'
      ? sleepSamples.value
          .filter((s) => asleepValues.includes(s.value))
          .reduce((acc, s) => {
            const ms = new Date(s.endDate).getTime() - new Date(s.startDate).getTime();
            return acc + ms;
          }, 0)
      : 0;
  const sleepMinutes = Math.round(sleepMs / 60000);

  return {
    id: `activity_hk_${dateId}`,
    userId,
    source: 'ios_healthkit',
    capturedAt: new Date().toISOString(),
    periodStart: from.toISOString(),
    periodEnd: to.toISOString(),
    timezone: getTimezone(),
    steps,
    distanceMeters,
    activeEnergyKcal,
    exerciseMinutes,
    workoutDone: exerciseMinutes >= 10 || steps >= 3000,
    heartRateAvg,
    sleepMinutes,
  };
}

export const getTodayActivityPghdFromHealthKit = async (
  userId: string,
): Promise<ActivityPGHD> => fetchDayActivity(userId, new Date());

export const getRecentDaysActivityPghdFromHealthKit = async (
  userId: string,
  days: number,
): Promise<ActivityPGHD[]> => {
  const results: ActivityPGHD[] = [];
  const today = new Date();
  for (let i = days - 1; i >= 0; i--) {
    const day = new Date(today);
    day.setDate(today.getDate() - i);
    try {
      results.push(await fetchDayActivity(userId, day));
    } catch {
      // 해당 날짜 데이터 없으면 건너뜀
    }
  }
  return results;
};

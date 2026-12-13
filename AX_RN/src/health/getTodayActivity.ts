import { Platform } from 'react-native';
import type { ActivityPGHD } from './types';
import { mockPghdHealthAdapter } from './adapters/mockPghdHealthAdapter';

const describeError = (error: unknown): string => {
  if (error instanceof Error) {
    return `${error.name}: ${error.message}${error.stack ? `\n${error.stack}` : ''}`;
  }

  try {
    return JSON.stringify(error);
  } catch {
    return String(error);
  }
};

export const getTodayActivity = async (userId: string): Promise<ActivityPGHD> => {
  try {
    if (Platform.OS === 'ios') {
      const {
        requestHealthKitPermissions,
        getTodayActivityPghdFromHealthKit,
      } = await import('./adapters/iosHealthKitAdapter') as typeof import('./adapters/iosHealthKitAdapter');
      await requestHealthKitPermissions();
      const activity = await getTodayActivityPghdFromHealthKit(userId);
      console.log('[PGHD] HealthKit', JSON.stringify({
        steps: activity.steps,
        exerciseMinutes: activity.exerciseMinutes,
        activeEnergyKcal: activity.activeEnergyKcal,
        distanceMeters: activity.distanceMeters,
        heartRateAvg: activity.heartRateAvg,
        sleepMinutes: activity.sleepMinutes,
      }));
      return activity;
    }
    if (Platform.OS === 'android') {
      const {
        getTodayActivityPghdFromHealthConnect,
      } = await import('./adapters/androidHealthConnectAdapter') as typeof import('./adapters/androidHealthConnectAdapter');
      const activity = await getTodayActivityPghdFromHealthConnect(userId);
      console.log('[PGHD] Health Connect', JSON.stringify({
        steps: activity.steps,
        exerciseMinutes: activity.exerciseMinutes,
        activeEnergyKcal: activity.activeEnergyKcal,
        distanceMeters: activity.distanceMeters,
        heartRateAvg: activity.heartRateAvg,
        sleepMinutes: activity.sleepMinutes,
      }));
      return activity;
    }
  } catch (e) {
    console.log('[PGHD] native health module failed, using mock:', describeError(e));
  }
  const mock = await mockPghdHealthAdapter.generateActivity();
  console.log('[PGHD] mock', JSON.stringify({
    steps: mock.steps,
    exerciseMinutes: mock.exerciseMinutes,
    activeEnergyKcal: mock.activeEnergyKcal,
  }));
  return mock;
};


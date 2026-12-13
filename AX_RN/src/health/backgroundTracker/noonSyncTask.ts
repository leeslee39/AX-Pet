import AsyncStorage from '@react-native-async-storage/async-storage';
import * as BackgroundFetch from 'expo-background-fetch';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';

import { API_BASE_URL } from '../../api/config';

export const NOON_SYNC_TASK = 'ax-noon-pghd-sync';

const LAST_SYNC_KEY = '@ax_noon_sync_date';

const todayDateStr = () => new Date().toISOString().slice(0, 10);

TaskManager.defineTask(NOON_SYNC_TASK, async () => {
  if (Platform.OS !== 'android') return BackgroundFetch.BackgroundFetchResult.NoData;
  try {
    const hour = new Date().getHours();
    if (hour < 12) return BackgroundFetch.BackgroundFetchResult.NoData;

    const lastSync = await AsyncStorage.getItem(LAST_SYNC_KEY);
    if (lastSync === todayDateStr()) return BackgroundFetch.BackgroundFetchResult.NoData;

    const userId = await AsyncStorage.getItem('user_id.v1');
    if (!userId) return BackgroundFetch.BackgroundFetchResult.Failed;

    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { aggregateRecord, initialize } = require('react-native-health-connect');
    await initialize();

    const midnight = new Date();
    midnight.setHours(0, 0, 0, 0);
    const now = new Date();
    const timeRangeFilter = {
      operator: 'between' as const,
      startTime: midnight.toISOString(),
      endTime: now.toISOString(),
    };

    const result = await aggregateRecord({ recordType: 'Steps', timeRangeFilter });
    const steps = Number(result.COUNT_TOTAL ?? 0);

    await fetch(`${API_BASE_URL}/api/pghd/sync/${userId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        steps,
        active_minutes: Math.round(steps / 90),
        sedentary_minutes: 0,
      }),
    });

    const completionKey = `coaching_done_${userId}_${todayDateStr()}`;
    const raw = await AsyncStorage.getItem(completionKey);
    const completions: boolean[] = raw ? JSON.parse(raw) : [];
    if (completions.some(Boolean)) {
      await fetch(`${API_BASE_URL}/api/coach/complete/${userId}`, { method: 'POST' });
    }

    await AsyncStorage.setItem(LAST_SYNC_KEY, todayDateStr());
    return BackgroundFetch.BackgroundFetchResult.NewData;
  } catch {
    return BackgroundFetch.BackgroundFetchResult.Failed;
  }
});

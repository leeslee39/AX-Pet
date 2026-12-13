import * as BackgroundFetch from 'expo-background-fetch';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';

import { NOON_SYNC_TASK } from './noonSyncTask';

export const registerNoonSync = async (): Promise<void> => {
  if (Platform.OS !== 'android') return;
  try {
    const isRegistered = await TaskManager.isTaskRegisteredAsync(NOON_SYNC_TASK);
    if (!isRegistered) {
      await BackgroundFetch.registerTaskAsync(NOON_SYNC_TASK, {
        minimumInterval: 15 * 60,
        stopOnTerminate: false,
        startOnBoot: true,
      });
    }
  } catch (e) {
    console.log('[NoonSync] register failed:', e);
  }
};

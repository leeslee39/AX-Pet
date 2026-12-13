import AsyncStorage from '@react-native-async-storage/async-storage';

const todayStr = () => new Date().toISOString().slice(0, 10);
const key = (userId: string) => `coaching_done_${userId}_${todayStr()}`;

export const loadCompletions = async (userId: string, count: number): Promise<boolean[]> => {
  try {
    const raw = await AsyncStorage.getItem(key(userId));
    if (!raw) return Array(count).fill(false);
    const arr = JSON.parse(raw) as boolean[];
    const pad = Array(Math.max(0, count - arr.length)).fill(false);
    return [...arr, ...pad].slice(0, count);
  } catch {
    return Array(count).fill(false);
  }
};

export const saveCompletions = async (userId: string, completions: boolean[]): Promise<void> => {
  await AsyncStorage.setItem(key(userId), JSON.stringify(completions));
};

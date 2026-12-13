import AsyncStorage from '@react-native-async-storage/async-storage';

const KEY = 'user_id.v1';

export const saveUserId = async (userId: string): Promise<void> => {
  await AsyncStorage.setItem(KEY, userId);
};

export const loadUserId = async (): Promise<string | null> => {
  return AsyncStorage.getItem(KEY);
};

import AsyncStorage from '@react-native-async-storage/async-storage';

const PERSONA_KEY = 'persona.v1';

export type StoredPersona = {
  determined: boolean;
  userId: string;
  name: string;
  birthDate: string | null;
  text: string;
};

export const savePersona = async (
  userId: string,
  name: string,
  birthDate: string | null,
  text: string,
): Promise<void> => {
  const payload: StoredPersona = { determined: true, userId, name, birthDate, text };
  await AsyncStorage.setItem(PERSONA_KEY, JSON.stringify(payload));
};

export const loadPersona = async (): Promise<StoredPersona | null> => {
  try {
    const raw = await AsyncStorage.getItem(PERSONA_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredPersona;
    return parsed.determined ? parsed : null;
  } catch {
    return null;
  }
};

export const clearPersona = async (): Promise<void> => {
  await AsyncStorage.removeItem(PERSONA_KEY);
};

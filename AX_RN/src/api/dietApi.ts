import { API_BASE_URL } from './config';

export type DietMission = {
  category: string;
  title: string;
  description?: string;
  examples?: string[];
  verify_hint?: string;
};

export type DietMissionResult = {
  status: 'pending' | 'success' | 'fail';
  detected_food: string | null;
  confidence: number | null;
  reason: string | null;
  attempts: number;
};

export type TodayDietMission = {
  mission: DietMission | null;
  result: DietMissionResult;
};

export type DietVerifyResponse = {
  success: boolean;
  detected_food: string;
  confidence: number;
  reason: string;
  attempts: number;
};

export const getTodayDietMission = async (userId: string): Promise<TodayDietMission> => {
  const res = await fetch(`${API_BASE_URL}/api/diet/today/${userId}`);
  if (!res.ok) {
    return {
      mission: null,
      result: { status: 'pending', detected_food: null, confidence: null, reason: null, attempts: 0 },
    };
  }
  return res.json() as Promise<TodayDietMission>;
};

/** 촬영한 음식 사진(local uri)을 서버에 올려 미션 달성 여부를 판정받는다. */
export const verifyDietMission = async (
  userId: string,
  imageUri: string,
): Promise<DietVerifyResponse | null> => {
  const form = new FormData();
  form.append('image', {
    uri: imageUri,
    name: 'food.jpg',
    type: 'image/jpeg',
  } as any);

  const res = await fetch(`${API_BASE_URL}/api/diet/verify/${userId}`, {
    method: 'POST',
    body: form,
  });
  if (!res.ok) return null;
  return res.json() as Promise<DietVerifyResponse>;
};

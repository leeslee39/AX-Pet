import { apiFetch, authHeaders } from './auth';
import { API_BASE_URL } from './config';
import { encryptionEnabled, fileToBase64 } from './secure';

// 암호화를 끈 빌드용 — 예전처럼 FormData 로 올린다
const plainUpload = async (path: string, uri: string) => {
  const form = new FormData();
  form.append('image', { uri, name: 'food.jpg', type: 'image/jpeg' } as any);
  return fetch(`${API_BASE_URL}${path}`, { method: 'POST', body: form, headers: await authHeaders() });
};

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
  const res = await apiFetch(`/api/diet/today/${userId}`);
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
  // 사진도 암호화 봉투에 넣어 보낸다 (서버가 multipart 로 다시 만들어 기존 API 에 넘긴다)
  const files = [{ field: 'image', name: 'food.jpg', type: 'image/jpeg', b64: await fileToBase64(imageUri) }];
  const res = encryptionEnabled()
    ? await apiFetch(`/api/diet/verify/${userId}`, { method: 'POST' }, files)
    : await plainUpload(`/api/diet/verify/${userId}`, imageUri);
  if (!res.ok) return null;
  return res.json() as Promise<DietVerifyResponse>;
};

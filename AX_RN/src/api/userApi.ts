import { apiFetch, ensureToken, saveToken } from './auth';
import { saveUserId } from '../storage/userStorage';

export type UserProfile = {
  userId: string;
  name: string;
  birthDate: string | null; // 'YYYY-MM-DD'
  age: number | null;
  gender: string | null;
  job: string | null;
};

const fnv1a32 = (str: string): number => {
  let hash = 0x811c9dc5;
  for (let i = 0; i < str.length; i++) {
    hash ^= str.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash;
};

const generateUserId = (name: string, birthDate: string | null): string => {
  const d = new Date();
  const ts =
    `${d.getFullYear()}` +
    `${String(d.getMonth() + 1).padStart(2, '0')}` +
    `${String(d.getDate()).padStart(2, '0')}` +
    `${String(d.getHours()).padStart(2, '0')}` +
    `${String(d.getMinutes()).padStart(2, '0')}`;
  const input = `${name}|${birthDate ?? ''}|${ts}`;
  return [input, input + 'b', input + 'c', input + 'd']
    .map((s) => fnv1a32(s).toString(16).padStart(8, '0'))
    .join('-');
};

const calcAge = (birthDate: string | null): number | null => {
  if (!birthDate) return null;
  const today = new Date();
  const birth = new Date(birthDate);
  let age = today.getFullYear() - birth.getFullYear();
  const m = today.getMonth() - birth.getMonth();
  if (m < 0 || (m === 0 && today.getDate() < birth.getDate())) age -= 1;
  return age;
};

export const createUser = async (
  profile: Omit<UserProfile, 'userId' | 'age'>,
): Promise<UserProfile> => {
  const userId = generateUserId(profile.name, profile.birthDate);
  const age = calcAge(profile.birthDate);

  const res = await apiFetch(`/api/users/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      user_id: userId,
      name: profile.name,
      age,
      gender: profile.gender,
    }),
  });

  if (res.status === 409) {
    await ensureToken(userId); // 이미 있는 사용자 — 토큰이 없으면 받아 둔다
  } else if (!res.ok) {
    throw new Error(`사용자 등록 실패: ${res.status}`);
  } else {
    const { token } = (await res.json()) as { token: string };
    await saveToken(userId, token);
  }

  await saveUserId(userId);
  return { userId, ...profile, age };
};

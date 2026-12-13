import * as SecureStore from 'expo-secure-store';

import { API_BASE_URL } from './config';

// 서버 API 토큰. 가입할 때(또는 토큰 기능 이전 가입자는 처음 켤 때 한 번) 서버가 준다.
// iOS 키체인에 두고, 잠금을 한 번 푼 뒤에는 백그라운드(산책·정오 동기화)에서도 읽을 수 있게 한다.
const KEY = 'api_token.v1';
const OPTS: SecureStore.SecureStoreOptions = { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK };

type Stored = { userId: string; token: string };
let cached: Stored | null | undefined;

const load = async (): Promise<Stored | null> => {
  if (cached !== undefined) return cached;
  try {
    const raw = await SecureStore.getItemAsync(KEY, OPTS);
    cached = raw ? (JSON.parse(raw) as Stored) : null;
  } catch {
    cached = null;
  }
  return cached;
};

export const saveToken = async (userId: string, token: string): Promise<void> => {
  cached = { userId, token };
  await SecureStore.setItemAsync(KEY, JSON.stringify(cached), OPTS);
};

export const getToken = async (): Promise<string | null> => (await load())?.token ?? null;

// 서버 API 호출 — 토큰을 붙인다. path 는 '/api/...'
export const apiFetch = async (path: string, init: RequestInit = {}): Promise<Response> => {
  const token = await getToken();
  const headers = { ...((init.headers as Record<string, string> | undefined) ?? {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  return fetch(`${API_BASE_URL}${path}`, { ...init, headers });
};

// 이 사용자의 토큰이 없으면 서버에서 한 번 받아 둔다 (토큰 기능 이전에 가입한 사용자용).
export const ensureToken = async (userId: string): Promise<void> => {
  if ((await load())?.userId === userId) return;
  const res = await fetch(`${API_BASE_URL}/api/users/${encodeURIComponent(userId)}/token`, { method: 'POST' });
  if (!res.ok) {
    console.log('[auth] 토큰 발급 실패:', res.status);
    return;
  }
  const { token } = (await res.json()) as { token: string };
  await saveToken(userId, token);
};

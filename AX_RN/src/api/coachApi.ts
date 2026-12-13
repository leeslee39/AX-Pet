import { API_BASE_URL } from './config';

export type Exercise = {
  name: string;
  options: Record<string, string | number>;
};

export type PghdGoal = {
  type: 'steps' | 'calories' | 'active_minutes' | 'distance';
  target: number;
  unit: string;
  label: string;
};

export type CoachingPlan = {
  goal: string;
  pghd_goals?: PghdGoal[];
  exercises: Exercise[];
  caution?: string;
  message?: string;
};

export type TodayCoaching = {
  plan: CoachingPlan | null;
  completion_status: 'pending' | 'done';
};

export const getTodayCoaching = async (userId: string): Promise<TodayCoaching> => {
  const res = await fetch(`${API_BASE_URL}/api/coach/today/${userId}`);
  if (!res.ok) return { plan: null, completion_status: 'pending' };
  return res.json() as Promise<TodayCoaching>;
};

export const requestCoaching = async (userId: string): Promise<CoachingPlan | null> => {
  const res = await fetch(`${API_BASE_URL}/api/coach/trigger/${userId}`, { method: 'POST' });
  if (!res.ok) return null;
  const data = await res.json() as { plan: CoachingPlan | null };
  return data.plan ?? null;
};

export const markCoachingComplete = async (userId: string): Promise<void> => {
  await fetch(`${API_BASE_URL}/api/coach/complete/${userId}`, { method: 'POST' });
};

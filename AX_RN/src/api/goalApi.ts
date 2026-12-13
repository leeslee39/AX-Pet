import { API_BASE_URL } from './config';

export type LongTermGoal = {
  id: number;
  goal_type: string;
  description: string;
  target_value: number | null;
  current_value: number | null;
  unit: string | null;
  target_date: string | null;   // YYYY-MM-DD
  progress_pct: number | null;  // 0~100
  created_at: string;
};

export const getActiveGoals = async (userId: string): Promise<LongTermGoal[]> => {
  try {
    const res = await fetch(`${API_BASE_URL}/api/goals/${userId}`);
    if (!res.ok) return [];
    const data = await res.json() as { goals: LongTermGoal[] };
    return data.goals ?? [];
  } catch {
    return [];
  }
};

export const recordGoalProgress = async (
  userId: string,
  goalId: number,
  value: number,
  note?: string,
): Promise<boolean> => {
  try {
    const res = await fetch(`${API_BASE_URL}/api/goals/${userId}/${goalId}/progress`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ value, note }),
    });
    return res.ok;
  } catch {
    return false;
  }
};

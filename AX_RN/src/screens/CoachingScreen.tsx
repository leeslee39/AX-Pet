import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import {
  AppState,
  ActivityIndicator,
  Alert,
  Animated,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';

import { getTodayCoaching, markCoachingComplete, requestCoaching, type CoachingPlan, type Exercise, type PghdGoal } from '../api/coachApi';
import { getActiveGoals, type LongTermGoal } from '../api/goalApi';
import { syncPghdToServer } from '../api/pghdApi';
import { loadCompletions, saveCompletions } from '../storage/coachingStorage';
import { loadUserId } from '../storage/userStorage';
import { getTodayActivity } from '../health/getTodayActivity';
import type { ActivityPGHD } from '../health/types';
import CounselingModal from '../components/CounselingModal';
import DietMissionCard from '../components/DietMissionCard';
import { getTodayDietMission, type DietMission, type DietMissionResult } from '../api/dietApi';

type Props = {
  userId: string;
  active: boolean;
};

const OPTION_LABELS: Record<string, string> = {
  sets: '세트',
  reps: '회',
  duration: '분',
  intensity: '강도',
  distance: 'm',
  rest: '초 휴식',
  calories: 'kcal',
};

const PGHD_GOAL_ICONS: Record<string, string> = {
  steps: '👟',
  calories: '🔥',
  active_minutes: '⏱',
  distance: '📍',
};

const getPghdCurrent = (goal: PghdGoal, activity: ActivityPGHD | null): number => {
  if (!activity) return 0;
  switch (goal.type) {
    case 'steps': return activity.steps;
    case 'calories': return activity.activeEnergyKcal;
    case 'active_minutes': return activity.exerciseMinutes;
    case 'distance': return activity.distanceMeters;
    default: return 0;
  }
};

function PghdGoalCard({ goal, activity }: { goal: PghdGoal; activity: ActivityPGHD | null }) {
  const current = getPghdCurrent(goal, activity);
  const ratio = Math.min(current / goal.target, 1);
  const pct = Math.round(ratio * 100);
  const done = ratio >= 1;

  return (
    <View style={pgStyles.card}>
      <View style={pgStyles.row}>
        <Text style={pgStyles.icon}>{PGHD_GOAL_ICONS[goal.type] ?? '•'}</Text>
        <Text style={pgStyles.label}>{goal.label}</Text>
        <Text style={[pgStyles.value, done && pgStyles.valueDone]}>
          {current.toLocaleString()} / {goal.target.toLocaleString()} {goal.unit}
        </Text>
      </View>
      <View style={pgStyles.barBg}>
        <View style={[pgStyles.barFill, { width: `${pct}%` as any }, done && pgStyles.barDone]} />
      </View>
    </View>
  );
}

const GOAL_TYPE_LABELS: Record<string, string> = {
  weight_loss: '체중 감량',
  muscle_gain: '근육 증가',
  endurance: '체력 향상',
  custom: '장기 목표',
};

const GOAL_TYPE_ICONS: Record<string, string> = {
  weight_loss: '⚖️',
  muscle_gain: '💪',
  endurance: '🏃',
  custom: '🎯',
};

function LongTermGoalCard({ goal }: { goal: LongTermGoal }) {
  const pct = goal.progress_pct ?? 0;
  const done = pct >= 100;
  const icon = GOAL_TYPE_ICONS[goal.goal_type] ?? '🎯';
  const typeLabel = GOAL_TYPE_LABELS[goal.goal_type] ?? goal.goal_type;

  const progressLabel = (() => {
    if (goal.current_value !== null && goal.target_value !== null && goal.unit) {
      return `${goal.current_value}${goal.unit} → ${goal.target_value}${goal.unit}`;
    }
    if (goal.current_value !== null && goal.unit) {
      return `현재 ${goal.current_value}${goal.unit}`;
    }
    return goal.description;
  })();

  const daysLeft = (() => {
    if (!goal.target_date) return null;
    // KST(UTC+9) 벽시계 날짜끼리의 순수 일수 차이로 계산한다.
    // 기기 타임존이 UTC면 'today'가 하루 어긋나므로(예: KST 00:45 = UTC 15:45 전날),
    // 현재 시각을 +9h 시프트한 뒤 UTC 게터로 KST 벽시계 날짜를 읽어 기기 타임존에 의존하지 않는다.
    const [ty, tm, td] = goal.target_date.split('-').map(Number);
    const targetUtc = Date.UTC(ty, tm - 1, td);
    const kstNow = new Date(Date.now() + 9 * 60 * 60 * 1000);
    const todayUtc = Date.UTC(kstNow.getUTCFullYear(), kstNow.getUTCMonth(), kstNow.getUTCDate());
    const diff = Math.round((targetUtc - todayUtc) / (1000 * 60 * 60 * 24));
    if (diff > 0) return `D-${diff}`;
    if (diff === 0) return 'D-DAY';
    return '기간 종료';
  })();

  return (
    <View style={ltStyles.card}>
      <View style={ltStyles.header}>
        <Text style={ltStyles.icon}>{icon}</Text>
        <View style={{ flex: 1 }}>
          <Text style={ltStyles.typeLabel}>{typeLabel}</Text>
          <Text style={ltStyles.desc} numberOfLines={1}>{goal.description}</Text>
        </View>
        {daysLeft && (
          <View style={[ltStyles.badge, done && ltStyles.badgeDone]}>
            <Text style={[ltStyles.badgeText, done && ltStyles.badgeTextDone]}>{daysLeft}</Text>
          </View>
        )}
      </View>
      <View style={ltStyles.progressRow}>
        <Text style={ltStyles.progressLabel}>{progressLabel}</Text>
        {goal.progress_pct !== null && (
          <Text style={[ltStyles.pct, done && ltStyles.pctDone]}>{pct}%</Text>
        )}
      </View>
      {goal.progress_pct !== null && (
        <View style={ltStyles.barBg}>
          <View style={[ltStyles.barFill, { width: `${pct}%` as any }, done && ltStyles.barDone]} />
        </View>
      )}
    </View>
  );
}

const ltStyles = StyleSheet.create({
  card: {
    backgroundColor: '#FAFAFA',
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#EEEEEE',
    padding: 14,
    gap: 10,
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  icon: { fontSize: 20 },
  typeLabel: { fontSize: 11, fontWeight: '600', color: '#AAAAAA', textTransform: 'uppercase' },
  desc: { fontSize: 14, fontWeight: '700', color: '#222222', marginTop: 1 },
  badge: {
    backgroundColor: '#F0F0F0',
    borderRadius: 10,
    paddingHorizontal: 8,
    paddingVertical: 3,
  },
  badgeDone: { backgroundColor: '#FF6B2C' },
  badgeText: { fontSize: 11, fontWeight: '700', color: '#888888' },
  badgeTextDone: { color: '#FFFFFF' },
  progressRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  progressLabel: { fontSize: 13, color: '#555555', fontWeight: '500' },
  pct: { fontSize: 13, fontWeight: '700', color: '#888888' },
  pctDone: { color: '#FF6B2C' },
  barBg: { height: 6, backgroundColor: '#EEEEEE', borderRadius: 3, overflow: 'hidden' },
  barFill: { height: 6, backgroundColor: '#FFBFA0', borderRadius: 3 },
  barDone: { backgroundColor: '#FF6B2C' },
});

const pgStyles = StyleSheet.create({
  card: {
    backgroundColor: '#FAFAFA',
    borderRadius: 14,
    borderWidth: 1,
    borderColor: '#EEEEEE',
    padding: 14,
    gap: 10,
  },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  icon: { fontSize: 16 },
  label: { fontSize: 14, fontWeight: '600', color: '#333333', flex: 1 },
  value: { fontSize: 13, color: '#888888', fontWeight: '500' },
  valueDone: { color: '#FF6B2C', fontWeight: '700' },
  barBg: { height: 6, backgroundColor: '#EEEEEE', borderRadius: 3, overflow: 'hidden' },
  barFill: { height: 6, backgroundColor: '#FFBFA0', borderRadius: 3 },
  barDone: { backgroundColor: '#FF6B2C' },
});

const todayLabel = () => {
  const d = new Date();
  const days = ['일', '월', '화', '수', '목', '금', '토'];
  return `${d.getMonth() + 1}월 ${d.getDate()}일 ${days[d.getDay()]}요일`;
};

function OptionChips({ options }: { options: Exercise['options'] }) {
  const chips = Object.entries(options).map(([k, v]) => {
    const label = OPTION_LABELS[k];
    if (label) return `${v}${label}`;
    return `${k}: ${v}`;
  });
  return (
    <View style={exStyles.chips}>
      {chips.map((chip, i) => (
        <View key={i} style={exStyles.chip}>
          <Text style={exStyles.chipText}>{chip}</Text>
        </View>
      ))}
    </View>
  );
}

function ExerciseCard({
  exercise,
  done,
  onToggle,
}: {
  exercise: Exercise;
  done: boolean;
  onToggle: () => void;
}) {
  return (
    <View style={[exStyles.card, done && exStyles.cardDone]}>
      <View style={exStyles.cardTop}>
        <Text style={[exStyles.name, done && exStyles.nameDone]}>{exercise.name}</Text>
        <TouchableOpacity
          style={[exStyles.checkBtn, done && exStyles.checkBtnDone]}
          onPress={onToggle}
          activeOpacity={0.75}
        >
          <Text style={[exStyles.checkIcon, done && exStyles.checkIconDone]}>
            {done ? '✓' : '○'}
          </Text>
          <Text style={[exStyles.checkLabel, done && exStyles.checkLabelDone]}>
            {done ? '완료' : '완료'}
          </Text>
        </TouchableOpacity>
      </View>
      <OptionChips options={exercise.options} />
    </View>
  );
}

const exStyles = StyleSheet.create({
  card: {
    backgroundColor: '#FAFAFA',
    borderRadius: 16,
    borderWidth: 1.5,
    borderColor: '#EEEEEE',
    padding: 16,
    gap: 12,
  },
  cardDone: { borderColor: '#FF6B2C', backgroundColor: '#FFF8F5' },
  cardTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  name: { fontSize: 16, fontWeight: '700', color: '#111111', flex: 1 },
  nameDone: { color: '#FF6B2C' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    backgroundColor: '#F0F0F0',
    borderRadius: 20,
    paddingHorizontal: 12,
    paddingVertical: 5,
  },
  chipText: { fontSize: 13, color: '#444444', fontWeight: '500' },
  checkBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    borderWidth: 1.5,
    borderColor: '#CCCCCC',
    borderRadius: 20,
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  checkBtnDone: { borderColor: '#FF6B2C', backgroundColor: '#FF6B2C' },
  checkIcon: { fontSize: 14, color: '#AAAAAA' },
  checkIconDone: { color: '#FFFFFF' },
  checkLabel: { fontSize: 13, fontWeight: '600', color: '#AAAAAA' },
  checkLabelDone: { color: '#FFFFFF' },
});

export default function CoachingScreen({ userId, active }: Props) {
  const [resolvedUserId, setResolvedUserId] = useState(userId);
  const [counselingOpen, setCounselingOpen] = useState(false);
  const [counselingMode, setCounselingMode] = useState<'auto' | 'manual' | 'morning'>('auto');
  const [todayActivity, setTodayActivity] = useState<ActivityPGHD | null>(null);
  const [plan, setPlan] = useState<CoachingPlan | null>(null);
  const [dietMission, setDietMission] = useState<DietMission | null>(null);
  const [dietResult, setDietResult] = useState<DietMissionResult | null>(null);
  const [longTermGoals, setLongTermGoals] = useState<LongTermGoal[]>([]);
  const [completions, setCompletions] = useState<boolean[]>([]);
  const [allDone, setAllDone] = useState(false);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const celebAnim = useRef(new Animated.Value(0)).current;
  const loadingActivityRef = useRef(false);

  // prop으로 userId가 없으면 userStorage에서 읽는다
  useEffect(() => {
    if (userId) { setResolvedUserId(userId); return; }
    loadUserId().then((id) => { if (id) setResolvedUserId(id); });
  }, [userId]);

  const loadActivity = async () => {
    const activityUserId = resolvedUserId || userId || 'ax_user_001';
    if (loadingActivityRef.current) return;
    loadingActivityRef.current = true;
    try {
      const activity = await getTodayActivity(activityUserId);
      setTodayActivity(activity);
    } catch (e) {
      console.log('[CoachingScreen] activity load 실패:', e);
    } finally {
      loadingActivityRef.current = false;
    }
  };

  const loadPlan = async (triggerIfMissing = false, silent = false) => {
    if (!resolvedUserId) return;
    if (!silent) setLoading(true);
    try {
      const { plan: fetched, completion_status } = await getTodayCoaching(resolvedUserId);
      if (fetched) {
        setPlan(fetched);
        const saved = await loadCompletions(resolvedUserId, fetched.exercises.length);
        // 서버가 pending인데 로컬이 전부 완료 → 코칭이 재생성된 경우, 새 플랜으로 초기화
        const effectiveSaved = (completion_status !== 'done' && saved.every(Boolean) && saved.length > 0)
          ? Array(fetched.exercises.length).fill(false)
          : saved;
        if (effectiveSaved !== saved) await saveCompletions(resolvedUserId, effectiveSaved);
        setCompletions(effectiveSaved);
        const isDone = completion_status === 'done' || effectiveSaved.every(Boolean);
        setAllDone(isDone);
        if (isDone) triggerCelebration();
      } else if (triggerIfMissing) {
        await generateCoaching();
      }
    } finally {
      setLoading(false);
    }
  };

  const generateCoaching = async () => {
    if (!resolvedUserId) return;
    setGenerating(true);
    try {
      const newPlan = await requestCoaching(resolvedUserId);
      if (newPlan) {
        setPlan(newPlan);
        setCompletions(Array(newPlan.exercises.length).fill(false));
        setAllDone(false);
        loadDietMission();   // 새 플랜에 포함된 오늘의 식습관 미션도 함께 갱신
      }
    } finally {
      setGenerating(false);
    }
  };

  const refreshGoals = () => {
    if (!resolvedUserId) return;
    getActiveGoals(resolvedUserId).then(setLongTermGoals);
  };

  const loadDietMission = async () => {
    if (!resolvedUserId) return;
    try {
      const { mission, result } = await getTodayDietMission(resolvedUserId);
      setDietMission(mission);
      setDietResult(result);
    } catch (e) {
      console.log('[CoachingScreen] diet mission load 실패:', e);
    }
  };

  useEffect(() => {
    if (!active || !resolvedUserId) return;
    loadPlan(false);
    refreshGoals();
    loadDietMission();
  }, [active, resolvedUserId]);

  // 다음날 첫 접속 감지 → 아침 상담 모달 자동 오픈
  useEffect(() => {
    if (!active || !resolvedUserId) return;
    const todayStr = new Date().toISOString().slice(0, 10);
    (async () => {
      const lastDate = await AsyncStorage.getItem('@ax_last_coaching_date');
      if (lastDate !== todayStr) {
        await AsyncStorage.setItem('@ax_last_coaching_date', todayStr);
        setCounselingMode('morning');
        setCounselingOpen(true);
      }
    })();
  }, [active, resolvedUserId]);

  useEffect(() => {
    if (!active) return;
    loadActivity();
  }, [active, resolvedUserId, userId]);

  // 앱이 포그라운드로 돌아올 때마다 활동 데이터 갱신
  useEffect(() => {
    if (!active || !resolvedUserId) return;
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') loadActivity();
    });
    return () => sub.remove();
  }, [active, resolvedUserId]);

  const triggerCelebration = () => {
    Animated.spring(celebAnim, { toValue: 1, useNativeDriver: true, friction: 6 }).start();
  };

  const toggleExercise = async (idx: number) => {
    const next = completions.map((v, i) => (i === idx ? !v : v));
    setCompletions(next);
    await saveCompletions(resolvedUserId, next);

    if (next.every(Boolean) && !allDone) {
      setAllDone(true);
      triggerCelebration();
      await markCoachingComplete(resolvedUserId);
      // 운동 완료 시점의 최신 PGHD를 가져와서 서버에 업로드
      const activityToSync = todayActivity ?? await getTodayActivity(resolvedUserId);
      if (activityToSync !== todayActivity) setTodayActivity(activityToSync);
      syncPghdToServer(resolvedUserId, activityToSync).catch(() => {});
      setTimeout(() => { setCounselingMode('auto'); setCounselingOpen(true); }, 1200);
    } else if (!next.every(Boolean) && allDone) {
      setAllDone(false);
      celebAnim.setValue(0);
    }
  };

  const renderContent = () => {
    if (loading) {
      return (
        <View style={styles.center}>
          <ActivityIndicator size="large" color="#FF6B2C" />
          <Text style={styles.loadingText}>코칭 불러오는 중...</Text>
        </View>
      );
    }

    if (generating) {
      return (
        <View style={styles.center}>
          <ActivityIndicator size="large" color="#FF6B2C" />
          <Text style={styles.loadingText}>오늘의 코칭을 생성하고 있어요</Text>
          <Text style={styles.loadingSubText}>잠시만 기다려 주세요</Text>
        </View>
      );
    }

    if (!plan) {
      return (
        <View style={styles.center}>
          <Text style={styles.emptyText}>오늘의 코칭이 아직 없어요</Text>
          <TouchableOpacity style={styles.genBtn} onPress={generateCoaching} activeOpacity={0.8}>
            <Text style={styles.genBtnText}>코칭 생성하기</Text>
          </TouchableOpacity>
        </View>
      );
    }

    return (
      <>
        {/* 목표 카드 */}
        <View style={styles.goalCard}>
          <Text style={styles.goalLabel}>오늘의 목표</Text>
          <Text style={styles.goalText}>{plan.goal}</Text>
        </View>

        {/* 완료 배너 */}
        {allDone ? (
          <Animated.View
            style={[styles.celebBanner, { transform: [{ scale: celebAnim }], opacity: celebAnim }]}
          >
            <Text style={styles.celebText}>🎉 오늘 운동 완료!</Text>
            <Text style={styles.celebSub}>상담 에이전트가 오늘 하루를 정리해드릴게요</Text>
          </Animated.View>
        ) : completions.some(Boolean) && (
          <TouchableOpacity
            style={styles.partialBanner}
            onPress={() => { setCounselingMode('manual'); setCounselingOpen(true); }}
            activeOpacity={0.8}
          >
            <Text style={styles.partialText}>
              {completions.filter(Boolean).length}개 완료 · 상담 에이전트에게 이야기하기 →
            </Text>
          </TouchableOpacity>
        )}

        {/* 식습관 미션 */}
        {dietMission && dietResult && (
          <DietMissionCard
            userId={resolvedUserId}
            mission={dietMission}
            result={dietResult}
            onResult={setDietResult}
          />
        )}

        {/* 장기 목표 진행도 */}
        {longTermGoals.length > 0 && (
          <>
            <Text style={styles.sectionTitle}>장기 목표 진행도</Text>
            {longTermGoals.map((g) => (
              <LongTermGoalCard key={g.id} goal={g} />
            ))}
          </>
        )}

        {/* PGHD 활동 목표 */}
        {plan.pghd_goals && plan.pghd_goals.length > 0 && (
          <>
            <TouchableOpacity
              onLongPress={() => console.log('[PGHD] todayActivity:', JSON.stringify(todayActivity, null, 2))}
              activeOpacity={1}
            >
              <Text style={styles.sectionTitle}>오늘의 활동 목표</Text>
            </TouchableOpacity>
            {plan.pghd_goals.map((g, i) => (
              <PghdGoalCard key={i} goal={g} activity={todayActivity} />
            ))}
          </>
        )}

        {/* 운동 목록 */}
        <Text style={styles.sectionTitle}>
          운동 {completions.filter(Boolean).length}/{plan.exercises.length}
        </Text>
        {plan.exercises.map((ex, i) => (
          <ExerciseCard
            key={i}
            exercise={ex}
            done={completions[i] ?? false}
            onToggle={() => toggleExercise(i)}
          />
        ))}

        {/* 주의사항 */}
        {plan.caution && (
          <View style={styles.cautionBox}>
            <Text style={styles.cautionLabel}>⚠ 주의사항</Text>
            <Text style={styles.cautionText}>{plan.caution}</Text>
          </View>
        )}

        {/* 응원 메시지 */}
        {plan.message && (
          <View style={styles.messageBox}>
            <Text style={styles.messageText}>"{plan.message}"</Text>
          </View>
        )}
      </>
    );
  };

  return (
    <View style={styles.container}>
      <StatusBar style="dark" />

      <CounselingModal
        visible={counselingOpen}
        userId={resolvedUserId}
        onClose={async () => {
          const wasMorning = counselingMode === 'morning';
          setCounselingOpen(false);
          if (wasMorning) {
            await generateCoaching();
          } else {
            loadPlan(false, true);
          }
          // 상담 중 목표 진행도가 기록됐을 수 있으니 목표 카드도 갱신
          refreshGoals();
        }}
        mode={counselingMode === 'morning' ? 'auto' : counselingMode}
        onCoachingUpdated={() => { loadPlan(false, true); refreshGoals(); }}
      />

      <View style={styles.header}>
        <View style={styles.headerLeft}>
          <View style={styles.headerDot} />
          <TouchableOpacity
            onLongPress={() =>
              Alert.alert('데이터 초기화', '모든 로컬 데이터를 삭제하고 처음부터 시작합니다.', [
                { text: '취소', style: 'cancel' },
                {
                  text: '초기화',
                  style: 'destructive',
                  onPress: async () => {
                    await AsyncStorage.clear();
                    Alert.alert('완료', '앱을 다시 시작해주세요.');
                  },
                },
              ])
            }
          >
            <Text style={styles.headerTitle}>오늘의 코칭</Text>
          </TouchableOpacity>
        </View>
        <TouchableOpacity
          onLongPress={() =>
            Alert.alert('코칭 재생성', '오늘 코칭을 다시 생성할까요?', [
              { text: '취소', style: 'cancel' },
              { text: '재생성', onPress: generateCoaching },
            ])
          }
        >
          <Text style={styles.headerDate}>{todayLabel()}</Text>
        </TouchableOpacity>
      </View>

      <ScrollView
        contentContainerStyle={styles.body}
        showsVerticalScrollIndicator={false}
      >
        {renderContent()}
      </ScrollView>

      {/* 상담 플로팅 버튼 */}
      <TouchableOpacity
        style={styles.fab}
        onPress={() => { setCounselingMode('manual'); setCounselingOpen(true); }}
        activeOpacity={0.85}
      >
        <Text style={styles.fabIcon}>💬</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFFFFF' },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingTop: 64,
    paddingBottom: 16,
    paddingHorizontal: 24,
    borderBottomWidth: 1,
    borderBottomColor: '#F0F0F0',
  },
  headerLeft: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  headerDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: '#FF6B2C' },
  headerTitle: { fontSize: 17, fontWeight: '700', color: '#111111' },
  headerDate: { fontSize: 13, color: '#888888' },
  body: { padding: 24, paddingBottom: 48, gap: 16 },

  center: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingTop: 80, gap: 16 },
  loadingText: { fontSize: 15, color: '#555555', marginTop: 8 },
  loadingSubText: { fontSize: 13, color: '#AAAAAA' },
  emptyText: { fontSize: 15, color: '#888888' },

  genBtn: {
    backgroundColor: '#FF6B2C',
    borderRadius: 24,
    paddingHorizontal: 28,
    paddingVertical: 14,
    marginTop: 8,
  },
  genBtnText: { fontSize: 15, fontWeight: '700', color: '#FFFFFF' },

  goalCard: {
    backgroundColor: '#FF6B2C',
    borderRadius: 16,
    padding: 20,
    gap: 6,
  },
  goalLabel: { fontSize: 12, fontWeight: '600', color: 'rgba(255,255,255,0.7)' },
  goalText: { fontSize: 16, fontWeight: '700', color: '#FFFFFF', lineHeight: 24 },

  celebBanner: {
    backgroundColor: '#FFF3EE',
    borderRadius: 16,
    borderWidth: 1.5,
    borderColor: '#FF6B2C',
    padding: 16,
    alignItems: 'center',
  },
  celebText: { fontSize: 17, fontWeight: '700', color: '#FF6B2C' },
  celebSub: { fontSize: 13, color: '#FF6B2C', opacity: 0.75, marginTop: 2 },
  partialBanner: {
    backgroundColor: '#FFF3EE',
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#FFD9C7',
    paddingHorizontal: 16,
    paddingVertical: 12,
  },
  partialText: { fontSize: 14, color: '#FF6B2C', fontWeight: '600' },

  sectionTitle: { fontSize: 14, fontWeight: '700', color: '#888888' },

  cautionBox: {
    backgroundColor: '#FFF8F0',
    borderRadius: 12,
    borderLeftWidth: 3,
    borderLeftColor: '#FF6B2C',
    padding: 14,
    gap: 4,
  },
  cautionLabel: { fontSize: 12, fontWeight: '700', color: '#FF6B2C' },
  cautionText: { fontSize: 14, color: '#555555', lineHeight: 20 },

  messageBox: {
    alignItems: 'center',
    paddingVertical: 8,
  },
  messageText: { fontSize: 14, color: '#888888', fontStyle: 'italic', textAlign: 'center', lineHeight: 22 },
  fab: {
    position: 'absolute',
    bottom: 36,
    right: 24,
    width: 56,
    height: 56,
    borderRadius: 28,
    backgroundColor: '#FF6B2C',
    alignItems: 'center',
    justifyContent: 'center',
    shadowColor: '#FF6B2C',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.35,
    shadowRadius: 8,
    elevation: 6,
  },
  fabIcon: { fontSize: 24 },
});

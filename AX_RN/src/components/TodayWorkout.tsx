import { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { getTodayCoaching, type Exercise } from '../api/coachApi';
import { loadCompletions } from '../storage/coachingStorage';

type Props = {
  userId: string;
  active: boolean; // 지도 탭이 보일 때마다 다시 읽는다 (코칭 탭에서 체크한 것 반영)
  onOpen: () => void; // 눌러서 코칭 탭으로
};

// 지도 위 '오늘의 운동' — 코칭 플랜의 운동 목록과 완료 진행도.
export default function TodayWorkout({ userId, active, onOpen }: Props) {
  const [exercises, setExercises] = useState<Exercise[] | null>(null);
  const [done, setDone] = useState<boolean[]>([]);
  const [serverDone, setServerDone] = useState(false);

  const load = useCallback(async () => {
    if (!userId) return;
    try {
      const { plan, completion_status } = await getTodayCoaching(userId);
      const list = plan?.exercises ?? [];
      setExercises(list);
      setDone(await loadCompletions(userId, list.length));
      setServerDone(completion_status === 'done');
    } catch (e) {
      console.log('[TodayWorkout] 불러오기 실패:', e);
    }
  }, [userId]);

  useEffect(() => {
    if (active) void load();
  }, [active, load]);

  if (exercises === null) return null;

  if (exercises.length === 0) {
    return (
      <TouchableOpacity style={styles.wrap} onPress={onOpen} activeOpacity={0.8}>
        <View style={styles.head}>
          <Text style={styles.title}>오늘의 운동</Text>
          <Text style={styles.more}>코칭 받기 ›</Text>
        </View>
        <Text style={styles.empty}>아직 오늘의 운동이 없어요</Text>
      </TouchableOpacity>
    );
  }

  const count = serverDone ? exercises.length : done.filter(Boolean).length;
  const total = exercises.length;
  const complete = count >= total;
  const pct = Math.round((count / total) * 100);

  return (
    <TouchableOpacity
      style={styles.wrap}
      onPress={onOpen}
      activeOpacity={0.8}
      accessibilityRole="button"
      accessibilityLabel={`오늘의 운동 ${total}개 중 ${count}개 완료. 눌러서 코칭으로 이동`}
    >
      <View style={styles.head}>
        <Text style={styles.title}>{complete ? '오늘의 운동 완료!' : '오늘의 운동'}</Text>
        <Text style={[styles.count, complete && styles.countDone]}>
          {count}/{total} ›
        </Text>
      </View>
      <View style={styles.track}>
        <View style={[styles.fill, { width: `${pct}%` }, complete && styles.fillDone]} />
      </View>
      <View style={styles.list}>
        {exercises.map((ex, i) => {
          const ok = serverDone || done[i];
          return (
            <View key={`${ex.name}-${i}`} style={[styles.chip, ok && styles.chipDone]}>
              <Text style={[styles.chipText, ok && styles.chipTextDone]} numberOfLines={1}>
                {ok ? '✓ ' : ''}
                {ex.name}
              </Text>
            </View>
          );
        })}
      </View>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  wrap: { marginTop: 10, paddingTop: 10, borderTopWidth: 1, borderTopColor: '#F2EDE8', gap: 8 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 13, fontWeight: '800', color: '#111111' },
  count: { fontSize: 13, fontWeight: '800', color: '#FF6B2C' },
  countDone: { color: '#43A047' },
  more: { fontSize: 12, fontWeight: '700', color: '#FF6B2C' },
  empty: { fontSize: 12, color: '#999999' },
  track: { height: 8, borderRadius: 4, backgroundColor: '#F2EDE8', overflow: 'hidden' },
  fill: { height: '100%', borderRadius: 4, backgroundColor: '#FF6B2C' },
  fillDone: { backgroundColor: '#66BB6A' },
  list: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  chip: { maxWidth: '100%', backgroundColor: '#FFF3EC', borderRadius: 10, paddingHorizontal: 9, paddingVertical: 4 },
  chipDone: { backgroundColor: '#EAF6EA' },
  chipText: { fontSize: 12, fontWeight: '600', color: '#C2501C' },
  chipTextDone: { color: '#3C8A40' },
});

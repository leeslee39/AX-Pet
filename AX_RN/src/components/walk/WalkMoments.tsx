import * as Haptics from 'expo-haptics';
import { useEffect } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import type { GameResult, InstantEvent } from '../../api/gameApi';
import { itemIcon } from '../../game/items';
import { shiftEvent, shiftResult } from '../../game/walkEngine';

const SHOW_MS = 4500;

const rewardText = (r: { item_id: string | null; qty: number; exp: number; affinity: number }) =>
  [
    r.item_id ? `${itemIcon(r.item_id)} ×${r.qty}` : null,
    r.exp ? `경험치 +${r.exp}` : null,
    r.affinity ? `친밀도 +${r.affinity}` : null,
  ]
    .filter(Boolean)
    .join('  ');

const resultLine = (r: GameResult) => {
  if (r.reason === 'timeout') return '시간이 다 됐어요. 다음에 또 놀자!';
  if (r.reason !== 'done') return '다음에 또 놀자!';
  return ['아쉬워요, 그래도 즐거웠어요!', '잘했어요!', '멋져요!', '완벽해요!'][r.stars];
};

// 걷는 중에 일어난 일을 한 장씩 보여준다 (미니게임 결과가 먼저).
export default function WalkMoments({ events, results }: { events: InstantEvent[]; results: GameResult[] }) {
  const result = results[0];
  const event = result ? undefined : events[0];
  const key = result ? `g${result.play_id}` : event ? `e${event.idx}` : null;
  const next = result ? shiftResult : shiftEvent;

  useEffect(() => {
    if (!key) return;
    void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
    const t = setTimeout(next, SHOW_MS);
    return () => clearTimeout(t);
    // key 가 바뀔 때만 새로 시작한다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (!key) return null;
  const title = result ? result.title : event!.title;
  const line = result ? resultLine(result) : event!.message;
  const reward = rewardText(result ?? event!);

  return (
    <TouchableOpacity style={styles.card} onPress={next} activeOpacity={0.9}>
      <Text style={styles.title}>{title}</Text>
      {result?.reason === 'done' && (
        <View style={styles.stars}>
          {[0, 1, 2].map((i) => (
            <Text key={i} style={[styles.star, i >= result.stars && styles.starOff]}>★</Text>
          ))}
        </View>
      )}
      <Text style={styles.line}>{line}</Text>
      {reward !== '' && <Text style={styles.reward}>{reward}</Text>}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#FFFFFF', borderRadius: 20, padding: 16, alignItems: 'center', gap: 5, borderWidth: 2, borderColor: '#FFD9C7' },
  title: { fontSize: 16, fontWeight: '800', color: '#111111' },
  line: { fontSize: 14, color: '#555555', textAlign: 'center' },
  reward: { fontSize: 14, fontWeight: '700', color: '#FF6B2C' },
  stars: { flexDirection: 'row', gap: 4 },
  star: { fontSize: 26, color: '#FFB52E' },
  starOff: { color: '#E8E1DA' },
});

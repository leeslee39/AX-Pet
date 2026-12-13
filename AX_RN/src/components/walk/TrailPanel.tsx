import { useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import type { Trail, WalkTotals } from '../../api/gameApi';

type Props = {
  nearest: { trail: Trail; distance: number } | null;
  pending: boolean; // 서버가 산책로를 만드는 중
  startRadius: number;
  multiplier: number;
  today: WalkTotals | null;
  onShow: (trail: Trail) => void;
  onStart: (trailId: string | null) => Promise<void>;
};

// 산책 전 패널: 가장 가까운 산책로 안내. 산책은 노란 길 근처로 가면 저절로 시작된다.
export default function TrailPanel({ nearest, pending, startRadius, multiplier, today, onShow, onStart }: Props) {
  const [starting, setStarting] = useState(false);

  const start = async (trailId: string | null) => {
    setStarting(true);
    try {
      await onStart(trailId);
    } finally {
      setStarting(false);
    }
  };

  const here = !!nearest && nearest.distance <= startRadius;
  const left = nearest?.trail.events.filter((e) => !e.done).length ?? 0;
  return (
    <View style={styles.card}>
      {nearest ? (
        <TouchableOpacity style={styles.row} onPress={() => onShow(nearest.trail)} activeOpacity={0.8}>
          <View style={styles.dot} />
          <View style={{ flex: 1 }}>
            <Text style={styles.title}>
              {here ? '산책로에 있어요' : `가장 가까운 산책로까지 ${Math.round(nearest.distance - startRadius)}m`}
            </Text>
            <Text style={styles.sub}>
              {(nearest.trail.length_m / 1000).toFixed(1)}km 한 바퀴 · 경험치 {multiplier}배
              {left ? ` · 깜짝 이벤트 ${left}곳` : ''}
            </Text>
          </View>
          <Text style={styles.show}>보기</Text>
        </TouchableOpacity>
      ) : pending ? (
        <View style={styles.row}>
          <ActivityIndicator color="#E0A800" />
          <Text style={[styles.sub, { flex: 1 }]}>이 동네의 산책로를 찾고 있어요…</Text>
        </View>
      ) : (
        <Text style={styles.sub}>오늘은 이 근처에 산책로가 없어요. 조금 움직이면 새 길이 보일 거예요.</Text>
      )}
      {here ? (
        // 방금 마친 길 위에서는 저절로 다시 시작하지 않으므로 버튼을 둔다
        <TouchableOpacity
          style={styles.primary}
          onPress={() => void start(nearest.trail.trail_id)}
          disabled={starting}
          activeOpacity={0.85}
        >
          {starting ? <ActivityIndicator color="#FFFFFF" /> : <Text style={styles.primaryText}>산책 시작</Text>}
        </TouchableOpacity>
      ) : (
        nearest && <Text style={styles.hint}>노란 길 근처로 걸어가면 산책이 저절로 시작돼요</Text>
      )}
      <View style={styles.foot}>
        <Text style={styles.small}>
          {today?.dist_m ? `오늘 ${(today.dist_m / 1000).toFixed(2)}km 걸었어요` : '오늘은 아직 걷기 전이에요'}
        </Text>
        <TouchableOpacity onPress={() => void start(null)} disabled={starting} hitSlop={10}>
          <Text style={styles.link}>그냥 걷기</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#FFFFFF', borderRadius: 22, padding: 16, gap: 10 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  dot: {
    width: 18, height: 18, borderRadius: 9, backgroundColor: '#FFC400',
    shadowColor: '#FFC400', shadowOpacity: 0.9, shadowRadius: 8, shadowOffset: { width: 0, height: 0 },
  },
  title: { fontSize: 16, fontWeight: '800', color: '#111111' },
  sub: { fontSize: 13, color: '#777777', marginTop: 2, lineHeight: 19 },
  hint: { fontSize: 13, fontWeight: '600', color: '#A87900', backgroundColor: '#FFF7D6', borderRadius: 10, padding: 9, overflow: 'hidden' },
  primary: { backgroundColor: '#FF6B2C', borderRadius: 14, paddingVertical: 14, alignItems: 'center' },
  primaryText: { fontSize: 15, fontWeight: '700', color: '#FFFFFF' },
  show: { fontSize: 13, fontWeight: '700', color: '#FF6B2C' },
  foot: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  small: { fontSize: 12, color: '#999999' },
  link: { fontSize: 12, color: '#888888', textDecorationLine: 'underline' },
});

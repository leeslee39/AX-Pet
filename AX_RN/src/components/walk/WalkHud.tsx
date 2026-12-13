import { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import type { WalkSnapshot } from '../../game/walkEngine';

type Props = { walk: WalkSnapshot; onFinish: () => Promise<void> };

const Stat = ({ value, label }: { value: string; label: string }) => (
  <View style={styles.stat}>
    <Text style={styles.value}>{value}</Text>
    <Text style={styles.label}>{label}</Text>
  </View>
);

// 산책 중 패널: 거리·걸은 시간·얻은 경험치, 코스 위 배수, 끝내기(한 번 더 확인).
export default function WalkHud({ walk, onFinish }: Props) {
  const [confirming, setConfirming] = useState(false);
  const [ending, setEnding] = useState(false);
  const s = walk.session;

  useEffect(() => {
    if (!confirming) return;
    const t = setTimeout(() => setConfirming(false), 4000);
    return () => clearTimeout(t);
  }, [confirming]);

  if (!s) return null;

  const status = walk.offline
    ? { text: '연결이 불안정해요. 잡히면 이어서 기록할게요.', color: '#D64545' }
    : walk.tooFast
      ? { text: '너무 빨라요! 걷는 속도일 때만 기록돼요.', color: '#D64545' }
      : walk.onRoute && walk.route
        ? { text: `산책로를 걷는 중 · 경험치 ${walk.route.exp_multiplier}배`, color: '#FF6B2C' }
        : walk.route
          ? { text: `노란 길을 따라가면 경험치가 ${walk.route.exp_multiplier}배예요`, color: '#888888' }
          : { text: '화면을 꺼도 계속 기록돼요', color: '#888888' };

  const finish = async () => {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setEnding(true);
    try {
      await onFinish();
    } finally {
      setEnding(false);
      setConfirming(false);
    }
  };

  return (
    <View style={styles.card}>
      <Text style={[styles.status, { color: status.color }]}>{status.text}</Text>
      <View style={styles.row}>
        <Stat value={(s.dist_m / 1000).toFixed(2)} label="km" />
        <Stat value={`${Math.floor(s.walk_min)}`} label="걸은 분" />
        <Stat value={`+${s.exp}`} label="경험치" />
        <Stat value={`+${s.affinity}`} label="친밀도" />
      </View>
      <TouchableOpacity
        style={[styles.end, confirming && styles.endConfirm]}
        onPress={finish}
        disabled={ending}
        activeOpacity={0.85}
      >
        {ending ? (
          <ActivityIndicator color="#FFFFFF" />
        ) : (
          <Text style={[styles.endText, confirming && { color: '#FFFFFF' }]}>
            {confirming ? '한 번 더 누르면 산책을 마쳐요' : '산책 마치기'}
          </Text>
        )}
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#FFFFFF', borderRadius: 22, padding: 16, gap: 12 },
  status: { fontSize: 13, fontWeight: '600' },
  row: { flexDirection: 'row' },
  stat: { flex: 1, alignItems: 'center' },
  value: { fontSize: 22, fontWeight: '800', color: '#111111', fontVariant: ['tabular-nums'] },
  label: { fontSize: 11, color: '#999999', marginTop: 2 },
  end: { borderRadius: 14, borderWidth: 1.5, borderColor: '#FF6B2C', paddingVertical: 12, alignItems: 'center' },
  endConfirm: { backgroundColor: '#FF6B2C' },
  endText: { fontSize: 15, fontWeight: '700', color: '#FF6B2C' },
});

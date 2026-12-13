import { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { adoptNextPet, switchPet, type GameState } from '../api/gameApi';
import { PET_SPECIES } from '../game/pets';
import { STAGES } from '../game/stages';
import PetAvatar from './PetAvatar';

type Props = {
  userId: string;
  game: GameState;
  onGameChange: (next: GameState) => void;
  onMessage: (message: string) => void;
};

const ADULT_LEVEL = STAGES.find((s) => s.stage === 'adult')?.minLevel ?? 15;

// 펫 보관함: 성체가 되면 다음 친구(새 알)를 들이거나, 다 키운 친구와 교대한다.
export default function PetCollection({ userId, game, onGameChange, onMessage }: Props) {
  const [busy, setBusy] = useState<'next' | number | null>(null);
  const [confirming, setConfirming] = useState(false);
  const adult = game.pet?.stage === 'adult';
  const raised = game.collection.length + (adult ? 1 : 0);

  useEffect(() => {
    if (!confirming) return;
    const t = setTimeout(() => setConfirming(false), 4000);
    return () => clearTimeout(t);
  }, [confirming]);

  const run = async (kind: 'next' | number, call: () => Promise<GameState>, message: (g: GameState) => string) => {
    setBusy(kind);
    try {
      const next = await call();
      onGameChange(next);
      onMessage(message(next));
    } catch (e) {
      onMessage(e instanceof Error ? e.message : '잠시 후 다시 시도해 주세요.');
    } finally {
      setBusy(null);
      setConfirming(false);
    }
  };

  const adopt = () =>
    confirming
      ? void run('next', () => adoptNextPet(userId), () => '새 알이 도착했어요!')
      : setConfirming(true);

  return (
    <View style={styles.card}>
      <View style={styles.head}>
        <Text style={styles.title}>펫 보관함</Text>
        <Text style={styles.count}>
          다 키운 친구 {raised} / {PET_SPECIES.length}
        </Text>
      </View>

      {game.can_adopt_next ? (
        <TouchableOpacity style={styles.next} onPress={adopt} disabled={busy !== null} activeOpacity={0.85}>
          <PetAvatar species={null} stage="egg" size={52} />
          <View style={{ flex: 1 }}>
            <Text style={styles.nextTitle}>
              {confirming ? `${game.pet?.name}(은)는 보관함에서 쉬어요` : '다음 친구 맞이하기'}
            </Text>
            <Text style={styles.nextSub}>
              {confirming ? '한 번 더 누르면 새 알을 받아요' : '새 알을 받아 처음부터 키워요'}
            </Text>
          </View>
          {busy === 'next' && <ActivityIndicator color="#FF6B2C" />}
        </TouchableOpacity>
      ) : (
        !adult && <Text style={styles.empty}>지금 펫이 Lv.{ADULT_LEVEL} 성체가 되면 다음 친구를 맞이할 수 있어요.</Text>
      )}

      {game.collection.length > 0 && (
        <View style={styles.grid}>
          {game.collection.map((p) => (
            <View key={p.pet_id} style={styles.cell}>
              <PetAvatar species={p.species} stage={p.stage} size={84} />
              <Text style={styles.name}>{p.name}</Text>
              <Text style={styles.level}>Lv.{p.level}</Text>
              <TouchableOpacity
                style={[styles.swap, !adult && { opacity: 0.4 }]}
                disabled={!adult || busy !== null}
                onPress={() => void run(p.pet_id, () => switchPet(userId, p.pet_id), () => `${p.name}(와)과 함께해요!`)}
              >
                {busy === p.pet_id ? <ActivityIndicator size="small" color="#FF6B2C" /> : <Text style={styles.swapText}>교대</Text>}
              </TouchableOpacity>
            </View>
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#FFFFFF', borderRadius: 20, padding: 18, gap: 14 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' },
  title: { fontSize: 16, fontWeight: '700', color: '#111111' },
  count: { fontSize: 12, color: '#999999' },
  empty: { fontSize: 13, color: '#999999', lineHeight: 20 },
  next: { flexDirection: 'row', alignItems: 'center', gap: 10, backgroundColor: '#FFF1EA', borderRadius: 16, padding: 12 },
  nextTitle: { fontSize: 15, fontWeight: '700', color: '#FF6B2C' },
  nextSub: { fontSize: 12, color: '#997766', marginTop: 2 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 14 },
  cell: { width: '33.33%', alignItems: 'center', gap: 2 },
  name: { fontSize: 14, fontWeight: '700', color: '#111111' },
  level: { fontSize: 11, color: '#999999' },
  swap: { marginTop: 4, borderWidth: 1.5, borderColor: '#FF6B2C', borderRadius: 10, paddingHorizontal: 14, paddingVertical: 4 },
  swapText: { fontSize: 12, fontWeight: '700', color: '#FF6B2C' },
});

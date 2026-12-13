import { useEffect, useRef } from 'react';
import { Modal, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import type { PetState, WalkSession } from '../../api/gameApi';
import PetSprite, { type PetSpriteHandle } from '../PetSprite';

type Props = { session: WalkSession | null; pet: PetState | null; onClose: () => void };

// 산책을 마친 뒤 요약.
export default function WalkSummary({ session, pet, onClose }: Props) {
  const sprite = useRef<PetSpriteHandle>(null);
  useEffect(() => {
    if (!session) return;
    const t = setTimeout(() => sprite.current?.play('happy'), 500);
    return () => clearTimeout(t);
  }, [session]);

  if (!session) return null;
  const onRoutePct = session.dist_m ? Math.round((session.on_route_m / session.dist_m) * 100) : 0;
  const rows: [string, string][] = [
    ['걸은 거리', `${(session.dist_m / 1000).toFixed(2)}km`],
    ['걸은 시간', `${Math.round(session.walk_min)}분`],
    ...(session.route_id ? ([['산책로 위에서', `${onRoutePct}%`]] as [string, string][]) : []),
    ['경험치', `+${session.exp}`],
    ['친밀도', `+${session.affinity}`],
  ];

  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <View style={styles.sheet}>
          {pet && <PetSprite ref={sprite} species={pet.species} stage={pet.stage} size={130} />}
          <Text style={styles.title}>{session.dist_m >= 100 ? '산책 완료!' : '산책을 마쳤어요'}</Text>
          <View style={styles.table}>
            {rows.map(([k, v]) => (
              <View key={k} style={styles.row}>
                <Text style={styles.key}>{k}</Text>
                <Text style={styles.value}>{v}</Text>
              </View>
            ))}
          </View>
          <TouchableOpacity style={styles.button} onPress={onClose} activeOpacity={0.85}>
            <Text style={styles.buttonText}>확인</Text>
          </TouchableOpacity>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)', justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: '#FFF9F4', borderTopLeftRadius: 28, borderTopRightRadius: 28,
    padding: 24, paddingBottom: 40, alignItems: 'center', gap: 12,
  },
  title: { fontSize: 22, fontWeight: '800', color: '#111111' },
  table: { alignSelf: 'stretch', backgroundColor: '#FFFFFF', borderRadius: 18, paddingHorizontal: 16 },
  row: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 11 },
  key: { fontSize: 14, color: '#777777' },
  value: { fontSize: 15, fontWeight: '700', color: '#111111' },
  button: { alignSelf: 'stretch', backgroundColor: '#FF6B2C', borderRadius: 16, paddingVertical: 15, alignItems: 'center' },
  buttonText: { fontSize: 16, fontWeight: '700', color: '#FFFFFF' },
});

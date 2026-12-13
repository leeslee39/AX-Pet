import { useEffect, useRef } from 'react';
import { Animated, Modal, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import type { PetState } from '../api/gameApi';
import type { PetStage } from '../game/stages';
import PetSprite, { type PetSpriteHandle } from './PetSprite';

type Props = {
  pet: PetState | null; // null 이면 닫힘
  onClose: () => void;
};

const COPY: Record<PetStage, { title: string; sub: (name: string) => string; button: string }> = {
  egg: { title: '', sub: () => '', button: '' },
  hatching: { title: '알에 금이 갔어요!', sub: (n) => `${n}(이)가 얼굴을 내밀었어요`, button: '만나러 가기' },
  baby: { title: '알을 깨고 나왔어요!', sub: (n) => `아기 ${n}(이)가 세상에 나왔어요`, button: '함께하기' },
  adult: { title: '다 자랐어요!', sub: (n) => `${n}(이)가 늠름한 성체가 되었어요`, button: '축하해 주기' },
};

type Spark = { left?: `${number}%`; right?: `${number}%`; top: `${number}%` };
const SPARKS: Spark[] = [
  { left: '18%', top: '22%' },
  { right: '16%', top: '30%' },
  { left: '26%', top: '62%' },
  { right: '24%', top: '56%' },
];

// 성장 단계가 오른 순간의 축하 화면 (시안 4번 화면).
export default function StageUpModal({ pet, onClose }: Props) {
  const sprite = useRef<PetSpriteHandle>(null);
  const twinkle = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!pet) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(twinkle, { toValue: 1, duration: 900, useNativeDriver: true }),
        Animated.timing(twinkle, { toValue: 0, duration: 900, useNativeDriver: true }),
      ]),
    );
    loop.start();
    const t = setTimeout(() => sprite.current?.play('levelUp'), 400);
    return () => {
      loop.stop();
      clearTimeout(t);
    };
  }, [pet, twinkle]);

  if (!pet) return null;
  const copy = COPY[pet.stage];

  return (
    <Modal visible animationType="fade" onRequestClose={onClose}>
      <View style={styles.root}>
        <View style={styles.glow} />
        {SPARKS.map((p, i) => (
          <Animated.Text
            key={i}
            style={[
              styles.spark,
              { left: p.left, right: p.right, top: p.top },
              { opacity: twinkle.interpolate({ inputRange: [0, 1], outputRange: i % 2 ? [1, 0.25] : [0.25, 1] }) },
            ]}
          >
            ✦
          </Animated.Text>
        ))}
        <View style={styles.center}>
          <Text style={styles.title}>{copy.title}</Text>
          <Text style={styles.sub}>{copy.sub(pet.name)}</Text>
          <TouchableOpacity activeOpacity={1} onPress={() => sprite.current?.play('happy')}>
            <PetSprite ref={sprite} species={pet.species} stage={pet.stage} size={240} />
          </TouchableOpacity>
          <Text style={styles.trait}>{pet.trait}</Text>
        </View>
        <TouchableOpacity style={styles.button} onPress={onClose} activeOpacity={0.85}>
          <Text style={styles.buttonText}>{copy.button}</Text>
        </TouchableOpacity>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#FFF9F4', paddingHorizontal: 24, paddingBottom: 40 },
  glow: {
    position: 'absolute',
    alignSelf: 'center',
    top: '22%',
    width: 340,
    height: 340,
    borderRadius: 170,
    backgroundColor: '#FFF1D6',
  },
  spark: { position: 'absolute', fontSize: 22, color: '#FFC24D' },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 8 },
  title: { fontSize: 26, fontWeight: '800', color: '#111111' },
  sub: { fontSize: 15, color: '#7A6C80' },
  trait: { fontSize: 14, color: '#FF6B2C', fontWeight: '600', textAlign: 'center' },
  button: { backgroundColor: '#FF6B2C', borderRadius: 16, paddingVertical: 16, alignItems: 'center' },
  buttonText: { fontSize: 16, fontWeight: '700', color: '#FFFFFF' },
});

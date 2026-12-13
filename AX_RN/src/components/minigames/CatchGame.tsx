import * as Haptics from 'expo-haptics';
import { useEffect, useRef, useState } from 'react';
import { Animated, Easing, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { type PetSpriteHandle } from '../PetSprite';
import GamePet from './GamePet';
import type { MiniGameProps } from './types';

const THROWS = 3;
const JUMP_MS = 900; // 올라갔다 내려오는 시간
const WINDOW_MS = 190; // 꼭대기에서 이만큼 안에 던지면 받아먹는다

// 간식 받아먹기: 펫이 뛰어올라 꼭대기에 있을 때 맞춰 간식 던지기, 세 번.
export default function CatchGame({ pet, onDone }: MiniGameProps) {
  const y = useRef(new Animated.Value(0)).current;
  const snack = useRef(new Animated.Value(0)).current;
  const peakAt = useRef(0);
  const sprite = useRef<PetSpriteHandle>(null);
  const marksRef = useRef<boolean[]>([]);
  const [marks, setMarks] = useState<boolean[]>([]);
  const [busy, setBusy] = useState(false);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const half = JUMP_MS / 2;
    const jump = () => {
      peakAt.current = Date.now() + half;
      Animated.sequence([
        Animated.timing(y, { toValue: -150, duration: half, easing: Easing.out(Easing.quad), useNativeDriver: true }),
        Animated.timing(y, { toValue: 0, duration: half, easing: Easing.in(Easing.quad), useNativeDriver: true }),
      ]).start();
      timer = setTimeout(jump, JUMP_MS + 500 + Math.random() * 900);
    };
    timer = setTimeout(jump, 900);
    return () => clearTimeout(timer);
  }, [y]);

  const toss = () => {
    if (busy || marksRef.current.length >= THROWS) return;
    const ok = Math.abs(Date.now() - peakAt.current) <= WINDOW_MS;
    setBusy(true);
    snack.setValue(0);
    Animated.timing(snack, { toValue: 1, duration: 260, useNativeDriver: true }).start(() => {
      snack.setValue(0);
      if (ok) sprite.current?.play('eat');
      void Haptics.impactAsync(ok ? Haptics.ImpactFeedbackStyle.Medium : Haptics.ImpactFeedbackStyle.Light);
      marksRef.current = [...marksRef.current, ok];
      setMarks(marksRef.current);
      setTimeout(() => {
        setBusy(false);
        if (marksRef.current.length >= THROWS) done.current(marksRef.current.filter(Boolean).length);
      }, 700);
    });
  };

  return (
    <View style={styles.root}>
      <Text style={styles.hint}>{pet.name}(이)가 가장 높이 뛰었을 때 던져 주세요</Text>
      <View style={styles.stage}>
        <Animated.View style={{ transform: [{ translateY: y }] }}>
          <GamePet ref={sprite} pet={pet} height={130} />
        </Animated.View>
        <Animated.Text
          style={[
            styles.snack,
            {
              opacity: snack.interpolate({ inputRange: [0, 0.05, 1], outputRange: [0, 1, 1] }),
              transform: [{ translateY: snack.interpolate({ inputRange: [0, 1], outputRange: [40, -240] }) }],
            },
          ]}
        >
          🍪
        </Animated.Text>
      </View>
      <View style={styles.marks}>
        {Array.from({ length: THROWS }, (_, i) => (
          <Text key={i} style={[styles.mark, marks[i] === undefined && { opacity: 0.25 }]}>
            {marks[i] === false ? '💨' : '🍪'}
          </Text>
        ))}
      </View>
      <TouchableOpacity style={[styles.button, busy && { opacity: 0.5 }]} onPressIn={toss} activeOpacity={0.8}>
        <Text style={styles.buttonText}>던지기</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16 },
  hint: { fontSize: 15, color: '#777777', textAlign: 'center' },
  stage: { alignSelf: 'stretch', borderRadius: 28, backgroundColor: '#FCEFD9', paddingBottom: 24, height: 380, justifyContent: 'flex-end', alignItems: 'center' },
  snack: { position: 'absolute', bottom: 0, fontSize: 34 },
  marks: { flexDirection: 'row', gap: 12 },
  mark: { fontSize: 26 },
  button: { backgroundColor: '#FF6B2C', borderRadius: 40, width: 150, paddingVertical: 20, alignItems: 'center' },
  buttonText: { fontSize: 19, fontWeight: '800', color: '#FFFFFF' },
});

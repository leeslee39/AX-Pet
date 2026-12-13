import * as Haptics from 'expo-haptics';
import { useEffect, useRef, useState } from 'react';
import { Animated, Easing, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { type PetSpriteHandle } from '../PetSprite';
import GamePet from './GamePet';
import type { MiniGameProps } from './types';

// 라운드마다 섞는 횟수와 한 번 섞는 시간(ms)
const ROUNDS = [
  { swaps: 4, ms: 430 },
  { swaps: 6, ms: 330 },
  { swaps: 8, ms: 250 },
];
const COUNT = 4;
const SLOT_W = 82;
const PET = 72;

type Phase = 'show' | 'shuffle' | 'pick' | 'reveal';

// 숨바꼭질: 펫이 덤불 하나에 쏙 숨고 덤불들이 자리를 바꾼다. 어디 있는지 골라 찾기, 세 번.
export default function HideGame({ pet, onDone }: MiniGameProps) {
  const xs = useRef(Array.from({ length: COUNT }, (_, i) => new Animated.Value(i * SLOT_W))).current; // 덤불별 위치
  const ys = useRef(Array.from({ length: COUNT }, () => new Animated.Value(0))).current;
  const slots = useRef(Array.from({ length: COUNT }, (_, i) => i)).current; // 덤불 → 자리
  const pop = useRef(new Animated.Value(0)).current; // 펫이 덤불 위로 올라온 정도
  const sprite = useRef<PetSpriteHandle>(null);
  const [round, setRound] = useState(0);
  const [phase, setPhase] = useState<Phase>('show');
  const [home, setHome] = useState(() => Math.floor(Math.random() * COUNT)); // 펫이 숨은 덤불
  const [picked, setPicked] = useState<number | null>(null);
  const [marks, setMarks] = useState<boolean[]>([]);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    let closed = false;
    const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
    const run = (a: Animated.CompositeAnimation) => new Promise<void>((r) => a.start(() => r()));
    const move = (v: Animated.Value, toValue: number, duration: number, easing = Easing.inOut(Easing.quad)) =>
      Animated.timing(v, { toValue, duration, easing, useNativeDriver: true });
    (async () => {
      setPicked(null);
      setPhase('show');
      await run(move(pop, 1, 350, Easing.out(Easing.back(1.8))));
      await wait(900);
      await run(move(pop, 0, 260));
      await wait(250);
      if (closed) return;
      setPhase('shuffle');
      const { swaps, ms } = ROUNDS[round];
      for (let i = 0; i < swaps && !closed; i++) {
        const a = Math.floor(Math.random() * COUNT);
        const b = (a + 1 + Math.floor(Math.random() * (COUNT - 1))) % COUNT;
        [slots[a], slots[b]] = [slots[b], slots[a]];
        // 하나는 앞으로, 하나는 뒤로 돌아 지나가게
        await run(
          Animated.parallel([
            move(xs[a], slots[a] * SLOT_W, ms),
            move(xs[b], slots[b] * SLOT_W, ms),
            Animated.sequence([move(ys[a], 30, ms / 2), move(ys[a], 0, ms / 2)]),
            Animated.sequence([move(ys[b], -30, ms / 2), move(ys[b], 0, ms / 2)]),
          ]),
        );
        await wait(60);
      }
      if (!closed) setPhase('pick');
    })();
    return () => {
      closed = true;
    };
  }, [round, pop, slots, xs, ys]);

  const pick = (bush: number) => {
    if (phase !== 'pick') return;
    const ok = bush === home;
    const next = [...marks, ok];
    setPicked(bush);
    setPhase('reveal');
    setMarks(next);
    void Haptics.notificationAsync(
      ok ? Haptics.NotificationFeedbackType.Success : Haptics.NotificationFeedbackType.Error,
    );
    Animated.timing(pop, { toValue: 1, duration: 300, easing: Easing.out(Easing.back(1.8)), useNativeDriver: true }).start(() =>
      sprite.current?.play(ok ? 'happy' : 'tap'),
    );
    setTimeout(() => {
      if (next.length === ROUNDS.length) {
        done.current(next.filter(Boolean).length);
        return;
      }
      pop.setValue(0);
      setHome(Math.floor(Math.random() * COUNT));
      setRound((r) => r + 1);
    }, 1700);
  };

  const text = {
    show: `${pet.name}(이)가 어디 숨는지 잘 보세요`,
    shuffle: '눈을 떼지 마세요!',
    pick: '어디 숨었을까요? 덤불을 눌러 보세요',
    reveal: picked === home ? '찾았다!' : '여기 있었어요!',
  }[phase];

  return (
    <View style={styles.root}>
      <Text style={styles.round}>{round + 1} / {ROUNDS.length}</Text>
      <Text style={styles.text}>{text}</Text>
      <View style={styles.field}>
        <View style={styles.row}>
          {xs.map((x, i) => (
            <Animated.View key={i} style={[styles.bush, { transform: [{ translateX: x }, { translateY: ys[i] }] }]}>
              {i === home && (
                <Animated.View
                  style={[
                    styles.pet,
                    {
                      opacity: pop.interpolate({ inputRange: [0, 0.1, 1], outputRange: [0, 1, 1] }),
                      transform: [{ translateY: pop.interpolate({ inputRange: [0, 1], outputRange: [30, -34] }) }],
                    },
                  ]}
                >
                  <GamePet ref={sprite} pet={pet} height={PET} />
                </Animated.View>
              )}
              <TouchableOpacity style={styles.leafBox} activeOpacity={0.8} onPress={() => pick(i)}>
                <View style={[styles.leaf, styles.leafL, picked === i && phase === 'reveal' && (i === home ? styles.right : styles.wrong)]} />
                <View style={[styles.leaf, styles.leafR, picked === i && phase === 'reveal' && (i === home ? styles.right : styles.wrong)]} />
                <View style={[styles.leaf, styles.leafC, picked === i && phase === 'reveal' && (i === home ? styles.right : styles.wrong)]} />
              </TouchableOpacity>
            </Animated.View>
          ))}
        </View>
      </View>
      <View style={styles.marks}>
        {ROUNDS.map((_, i) => (
          <View key={i} style={[styles.mark, marks[i] === true && styles.ok, marks[i] === false && styles.miss]} />
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16 },
  round: { fontSize: 15, fontWeight: '700', color: '#FF6B2C' },
  text: { fontSize: 18, fontWeight: '800', color: '#333333', textAlign: 'center' },
  field: { width: SLOT_W * COUNT + 12, height: 290, borderRadius: 28, backgroundColor: '#DDF0CF', justifyContent: 'center', paddingLeft: 6 },
  row: { height: 120 },
  bush: { position: 'absolute', width: SLOT_W, height: 120, alignItems: 'center', justifyContent: 'flex-end' },
  pet: { position: 'absolute', bottom: 18 },
  leafBox: { width: SLOT_W, height: 66 },
  leaf: { position: 'absolute', backgroundColor: '#5FA653' },
  leafL: { left: 2, bottom: 0, width: 44, height: 44, borderRadius: 22 },
  leafR: { right: 2, bottom: 0, width: 44, height: 44, borderRadius: 22, backgroundColor: '#579B4C' },
  leafC: { left: 15, bottom: 4, width: 52, height: 56, borderRadius: 26, backgroundColor: '#6DB560' },
  right: { backgroundColor: '#FFC83D' },
  wrong: { backgroundColor: '#B7AFA6' },
  marks: { flexDirection: 'row', gap: 10 },
  mark: { width: 18, height: 18, borderRadius: 9, backgroundColor: '#E8E1DA' },
  ok: { backgroundColor: '#5CB85C' },
  miss: { backgroundColor: '#E57373' },
});

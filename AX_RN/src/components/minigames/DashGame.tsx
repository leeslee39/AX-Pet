import * as Haptics from 'expo-haptics';
import { useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  runOnJS,
  useAnimatedStyle,
  useFrameCallback,
  useSharedValue,
  type SharedValue,
} from 'react-native-reanimated';

import GamePet from './GamePet';
import type { MiniGameProps } from './types';

const DURATION_S = 22;
const SPEED = 250; // 장애물이 다가오는 속도(px/초)
const PET = 88;
const PET_X = 26;
const GROUND = 96; // 바닥 높이
const JUMP_V = 760;
const GRAVITY = 2100;

type Item = { id: number; at: number; kind: 'rock' | 'berry'; icon: string };

// 물건은 '펫에게 닿는 시각'만 정해 두고 위치는 시간으로 계산한다.
function makeItems(): Item[] {
  const items: Item[] = [];
  let at = 2.4;
  while (at < DURATION_S - 0.8) {
    const id = items.length;
    if (Math.random() < 0.68) {
      items.push({ id, at, kind: 'rock', icon: ['🪨', '🪵', '🌵'][Math.floor(Math.random() * 3)] });
      if (Math.random() < 0.45) items.push({ id: id + 1, at, kind: 'berry', icon: '🍓' }); // 뛰어넘으며 먹기
    } else {
      items.push({ id, at, kind: 'berry', icon: '🍓' });
    }
    at += 1.05 + Math.random() * 0.75;
  }
  return items;
}

function ItemView({ item, t, gone }: { item: Item; t: SharedValue<number>; gone: boolean }) {
  const style = useAnimatedStyle(() => ({
    transform: [{ translateX: PET_X + PET / 2 - 19 + (item.at - t.value) * SPEED }],
  }));
  return (
    <Animated.Text
      style={[styles.item, { bottom: item.kind === 'rock' ? GROUND - 6 : GROUND + 112, opacity: gone ? 0 : 1 }, style]}
    >
      {item.icon}
    </Animated.Text>
  );
}

// 장애물 달리기: 톡 눌러 점프. 부딪힌 횟수로 별을 정하고, 산딸기가 부딪힌 것을 하나씩 만회해 준다.
export default function DashGame({ pet, onDone }: MiniGameProps) {
  const items = useMemo(makeItems, []);
  const t = useSharedValue(0);
  const y = useSharedValue(0); // 바닥에서 떠 있는 높이
  const vy = useSharedValue(0);
  const shake = useSharedValue(0);
  const handled = useSharedValue<boolean[]>(items.map(() => false));
  const over = useSharedValue(false);
  const [gone, setGone] = useState<Set<number>>(new Set());
  const [hits, setHits] = useState(0);
  const [berries, setBerries] = useState(0);
  const score = useRef({ hits: 0, berries: 0 });

  const onHit = () => {
    score.current.hits += 1;
    setHits(score.current.hits);
    void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Heavy);
  };
  const onBerry = (index: number) => {
    score.current.berries += 1;
    setBerries(score.current.berries);
    setGone((g) => new Set(g).add(index));
    void Haptics.selectionAsync();
  };
  const finish = () => {
    const misses = score.current.hits - Math.floor(score.current.berries / 4);
    onDone(misses <= 1 ? 3 : misses <= 3 ? 2 : misses <= 6 ? 1 : 0);
  };

  useFrameCallback((frame) => {
    if (over.value) return;
    const dt = Math.min(0.05, (frame.timeSincePreviousFrame ?? 16) / 1000);
    t.value += dt;
    if (y.value > 0 || vy.value > 0) {
      vy.value -= GRAVITY * dt;
      y.value = Math.max(0, y.value + vy.value * dt);
      if (y.value === 0) vy.value = 0;
    }
    shake.value = Math.max(0, shake.value - dt * 3);
    for (let i = 0; i < items.length; i++) {
      if (handled.value[i]) continue;
      const dx = (items[i].at - t.value) * SPEED;
      if (dx < -40) {
        handled.value[i] = true;
      } else if (dx < 30) {
        if (items[i].kind === 'rock' && dx > -24 && y.value < 26) {
          handled.value[i] = true;
          shake.value = 1;
          runOnJS(onHit)();
        } else if (items[i].kind === 'berry' && y.value > 46) {
          handled.value[i] = true;
          runOnJS(onBerry)(i);
        }
      }
    }
    if (t.value >= DURATION_S) {
      over.value = true;
      runOnJS(finish)();
    }
  });

  const jump = () => {
    if (y.value <= 1) {
      vy.value = JUMP_V;
      void Haptics.selectionAsync();
    }
  };

  const petStyle = useAnimatedStyle(() => ({
    transform: [
      { translateY: -y.value },
      { rotate: `${Math.sin(shake.value * 22) * shake.value * 14}deg` },
    ],
    opacity: shake.value > 0 && Math.sin(shake.value * 30) > 0 ? 0.45 : 1,
  }));
  const grass = useAnimatedStyle(() => ({ transform: [{ translateX: -((t.value * SPEED) % 48) }] }));
  const hills = useAnimatedStyle(() => ({ transform: [{ translateX: -((t.value * SPEED * 0.22) % 200) }] }));
  const bar = useAnimatedStyle(() => ({ width: `${Math.min(100, (t.value / DURATION_S) * 100)}%` }));

  return (
    <Pressable style={styles.root} onPressIn={jump}>
      <View style={styles.track}>
        <Animated.View style={[styles.fill, bar]} />
      </View>
      <View style={styles.score}>
        <Text style={styles.scoreText}>🍓 {berries}</Text>
        <Text style={styles.scoreText}>💥 {hits}</Text>
      </View>
      <View style={styles.scene}>
        <Animated.View style={[styles.hills, hills]}>
          {Array.from({ length: 6 }, (_, i) => (
            <View key={i} style={[styles.hill, i % 2 ? styles.hillSmall : null, { left: i * 100 }]} />
          ))}
        </Animated.View>
        <View style={styles.ground} />
        <Animated.View style={[styles.grass, grass]}>
          {Array.from({ length: 14 }, (_, i) => (
            <View key={i} style={[styles.tuft, { left: i * 48 }]} />
          ))}
        </Animated.View>
        {items.map((it, i) => (
          <ItemView key={it.id + it.kind} item={it} t={t} gone={gone.has(i)} />
        ))}
        <Animated.View style={[styles.pet, petStyle]}>
          <GamePet pet={pet} height={PET} walking />
        </Animated.View>
      </View>
      <Text style={styles.hint}>아무 데나 톡! 눌러 점프</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignSelf: 'stretch', justifyContent: 'center', gap: 14 },
  track: { height: 8, borderRadius: 4, backgroundColor: '#EFE6DE', overflow: 'hidden' },
  fill: { height: 8, borderRadius: 4, backgroundColor: '#FF6B2C' },
  score: { flexDirection: 'row', justifyContent: 'space-between' },
  scoreText: { fontSize: 18, fontWeight: '800', color: '#333333' },
  scene: { height: 380, borderRadius: 28, backgroundColor: '#CFEBFA', overflow: 'hidden' },
  hills: { position: 'absolute', bottom: GROUND - 40, left: 0 },
  hill: { position: 'absolute', bottom: 0, width: 190, height: 130, borderRadius: 95, backgroundColor: '#B5DDB0' },
  hillSmall: { height: 90, backgroundColor: '#A5D29F' },
  ground: { position: 'absolute', left: 0, right: 0, bottom: 0, height: GROUND, backgroundColor: '#8CC67C' },
  grass: { position: 'absolute', bottom: GROUND - 14, left: 0 },
  tuft: { position: 'absolute', bottom: 0, width: 24, height: 7, borderRadius: 4, backgroundColor: '#6FAE60' },
  item: { position: 'absolute', left: 0, fontSize: 34 },
  pet: { position: 'absolute', left: PET_X, bottom: GROUND - 10 },
  hint: { fontSize: 15, color: '#777777', textAlign: 'center' },
});

import * as Haptics from 'expo-haptics';
import { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import GamePet from './GamePet';
import type { MiniGameProps } from './types';

const CHANT = '무궁화 꽃이 피었습니다';
const LIMIT_MS = 40_000;
const REACH_MS = 11_000; // 쉬지 않고 누르면 이만큼 걸려 도착
const GRACE_MS = 280; // 돌아본 순간 손을 뗄 시간
const LOOK_MS = 1500;
const STEP_MS = 50;

// 무궁화 꽃이 피었습니다: 버튼을 누르는 동안 다가가고, 펫이 돌아보면 손을 떼야 한다. 걸리면 뒤로 밀려난다.
export default function FreezeGame({ pet, onDone }: MiniGameProps) {
  const [chars, setChars] = useState(0); // 지금까지 외친 글자 수
  const [looking, setLooking] = useState(false);
  const [progress, setProgress] = useState(0); // 0~1
  const [caught, setCaught] = useState(0);
  const [flash, setFlash] = useState(false);
  const [holding, setHolding] = useState(false);
  const hold = useRef(false);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    let at = 0;
    let times = 0;
    let ended = false;
    let look = false;
    let mark = 0; // 지금 단계가 시작된 시각
    let safe = false; // 이번 돌아보기에서 이미 걸렸는지
    let charMs = 170;
    const t0 = Date.now();
    mark = t0;
    const end = (stars: number) => {
      ended = true;
      clearInterval(timer);
      setTimeout(() => done.current(stars), 500);
    };
    const timer = setInterval(() => {
      if (ended) return;
      const now = Date.now();
      if (!look) {
        const n = Math.min(CHANT.length, Math.floor((now - mark) / charMs));
        setChars(n);
        if (n >= CHANT.length) {
          look = true;
          safe = false;
          mark = now;
          setLooking(true);
          void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Heavy);
        }
      } else {
        if (hold.current && now - mark > GRACE_MS && !safe) {
          safe = true;
          times += 1;
          at = Math.max(0, at - 0.25);
          setCaught(times);
          setProgress(at);
          setFlash(true);
          setTimeout(() => setFlash(false), 450);
          void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
        }
        if (now - mark > LOOK_MS) {
          look = false;
          mark = now;
          charMs = 80 + Math.random() * 190; // 외치는 속도가 매번 달라 방심할 수 없다
          setLooking(false);
          setChars(0);
        }
      }
      if (hold.current && !look) {
        at = Math.min(1, at + STEP_MS / REACH_MS);
        setProgress(at);
        if (at >= 1) {
          void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
          end(times === 0 ? 3 : times === 1 ? 2 : 1);
          return;
        }
      }
      if (now - t0 > LIMIT_MS) end(0);
    }, STEP_MS);
    return () => {
      ended = true;
      clearInterval(timer);
    };
  }, []);

  const press = (v: boolean) => {
    hold.current = v;
    setHolding(v);
  };

  return (
    <View style={[styles.root, looking && styles.look, flash && styles.flash]}>
      <View style={[styles.bubble, looking && styles.bubbleLook]}>
        <Text style={[styles.chant, looking && { color: '#FFFFFF' }]}>{looking ? '돌아봤다! 멈춰!' : CHANT.slice(0, chars) || '…'}</Text>
      </View>
      <View style={styles.field}>
        {/* 등을 돌리고 있을 때는 뒤집고 어둡게 */}
        <View style={[styles.pet, !looking && { transform: [{ scaleX: -1 }], opacity: 0.55 }]}>
          <GamePet pet={pet} height={104} />
        </View>
        {looking && <Text style={styles.eyes}>👀</Text>}
        <View style={styles.path}>
          <View style={[styles.walked, { height: `${progress * 100}%` }]} />
        </View>
        <Text style={[styles.me, { bottom: 8 + progress * 190 }]}>{holding && !looking ? '🏃' : '🧍'}</Text>
      </View>
      <Text style={styles.status}>{flash ? '들켰어요!' : caught ? `${caught}번 들켰어요` : '들키지 않고 다가가세요'}</Text>
      <Pressable style={[styles.button, holding && styles.buttonDown]} onPressIn={() => press(true)} onPressOut={() => press(false)}>
        <Text style={styles.buttonText}>누르고 있으면 살금살금</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignSelf: 'stretch', alignItems: 'center', justifyContent: 'center', gap: 16, borderRadius: 28 },
  look: { backgroundColor: '#FFE9E3' },
  flash: { backgroundColor: '#FFB8A6' },
  bubble: { minWidth: 230, backgroundColor: '#FFFFFF', borderRadius: 18, paddingVertical: 12, paddingHorizontal: 18, alignItems: 'center' },
  bubbleLook: { backgroundColor: '#E8503A' },
  chant: { fontSize: 18, fontWeight: '800', color: '#333333' },
  field: { width: 280, height: 350, borderRadius: 28, backgroundColor: '#E3F1D6', alignItems: 'center' },
  pet: { marginTop: 16 },
  eyes: { position: 'absolute', top: 16, right: 60, fontSize: 30 },
  path: { position: 'absolute', bottom: 20, width: 14, height: 200, borderRadius: 7, backgroundColor: '#C9DFB8', justifyContent: 'flex-end', overflow: 'hidden' },
  walked: { backgroundColor: '#FFC83D', borderRadius: 7 },
  me: { position: 'absolute', fontSize: 38 },
  status: { fontSize: 15, fontWeight: '600', color: '#777777' },
  button: { alignSelf: 'stretch', marginHorizontal: 12, backgroundColor: '#FF6B2C', borderRadius: 26, paddingVertical: 26, alignItems: 'center' },
  buttonDown: { backgroundColor: '#E2551A', transform: [{ scale: 0.97 }] },
  buttonText: { fontSize: 18, fontWeight: '800', color: '#FFFFFF' },
});

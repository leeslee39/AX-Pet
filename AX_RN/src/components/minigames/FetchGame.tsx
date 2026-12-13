import * as Haptics from 'expo-haptics';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, Easing, PanResponder, StyleSheet, Text, View } from 'react-native';

import { type PetSpriteHandle } from '../PetSprite';
import GamePet from './GamePet';
import type { MiniGameProps } from './types';

const THROWS = 3;
const FIELD_W = 320;
const FIELD_H = 460;
const PET = 110;
const BALL = 44;
const CATCH_PX = 62; // 공이 펫에서 이만큼 안에 떨어지면 받는다

// 공 던지기: 좌우로 움직이는 펫 쪽으로 공을 쓸어 올려 던진다, 세 번.
export default function FetchGame({ pet, onDone }: MiniGameProps) {
  const petX = useRef(new Animated.Value(0)).current; // 필드 가운데 기준
  const petXNow = useRef(0);
  const ball = useRef(new Animated.ValueXY({ x: 0, y: 0 })).current;
  const flying = useRef(false);
  const sprite = useRef<PetSpriteHandle>(null);
  const [marks, setMarks] = useState<boolean[]>([]);
  const marksRef = useRef<boolean[]>([]);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    const id = petX.addListener(({ value }) => (petXNow.current = value));
    const go = (toValue: number) =>
      Animated.timing(petX, { toValue, duration: 1500, easing: Easing.inOut(Easing.quad), useNativeDriver: false });
    const loop = Animated.loop(Animated.sequence([go(95), go(-95)]));
    loop.start();
    return () => {
      loop.stop();
      petX.removeListener(id);
    };
  }, [petX]);

  const responder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: () => !flying.current && marksRef.current.length < THROWS,
        onPanResponderRelease: (_, g) => {
          if (g.dy > -40) return; // 위로 쓸어 올린 것만
          flying.current = true;
          const landY = -(FIELD_H - 24 - PET / 2 - 14 - BALL / 2);
          const landX = Math.max(-FIELD_W / 2, Math.min(FIELD_W / 2, (g.dx / -g.dy) * -landY));
          Animated.timing(ball, {
            toValue: { x: landX, y: landY },
            duration: 480,
            easing: Easing.out(Easing.quad),
            useNativeDriver: false,
          }).start(() => {
            const ok = Math.abs(landX - petXNow.current) < CATCH_PX;
            sprite.current?.play(ok ? 'happy' : 'tap');
            void Haptics.impactAsync(ok ? Haptics.ImpactFeedbackStyle.Medium : Haptics.ImpactFeedbackStyle.Light);
            marksRef.current = [...marksRef.current, ok];
            setMarks(marksRef.current);
            setTimeout(() => {
              ball.setValue({ x: 0, y: 0 });
              flying.current = false;
              if (marksRef.current.length >= THROWS) done.current(marksRef.current.filter(Boolean).length);
            }, 900);
          });
        },
      }),
    [ball],
  );

  return (
    <View style={styles.root}>
      <Text style={styles.hint}>공을 {pet.name} 쪽으로 쓸어 올려 던지세요</Text>
      <View style={styles.field} {...responder.panHandlers}>
        <Animated.View style={[styles.pet, { transform: [{ translateX: petX }] }]}>
          <GamePet ref={sprite} pet={pet} height={PET} walking />
        </Animated.View>
        <Animated.Text style={[styles.ball, { transform: ball.getTranslateTransform() }]}>⚾</Animated.Text>
      </View>
      <View style={styles.marks}>
        {Array.from({ length: THROWS }, (_, i) => (
          <Text key={i} style={[styles.mark, marks[i] === undefined && { opacity: 0.25 }]}>
            {marks[i] === false ? '💨' : '⚾'}
          </Text>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 14 },
  hint: { fontSize: 15, color: '#777777' },
  field: { width: FIELD_W, height: FIELD_H, borderRadius: 28, backgroundColor: '#E4F2D8', alignItems: 'center', overflow: 'hidden' },
  pet: { position: 'absolute', top: 24 },
  ball: { position: 'absolute', bottom: 14, fontSize: BALL - 6 },
  marks: { flexDirection: 'row', gap: 12 },
  mark: { fontSize: 26 },
});

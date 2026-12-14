import * as Haptics from 'expo-haptics';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Animated, Easing, PanResponder, StyleSheet, Text, View } from 'react-native';

import type { PetStage } from '../game/stages';
import PetSprite, { type PetSpriteHandle } from './PetSprite';
import { bodyBoxInView, PAD, S } from './SkinnedPet';

// 펫 페이지의 터치 놀이.
//  - 톡: 머리는 갸웃, 몸은 간지럼
//  - 연타: 어지러워함
//  - 쓰다듬기(드래그): 손가락 쪽으로 고개를 돌리고, 충분히 쓰다듬으면 하트
//  - 꾹 누르기: 눌렸다가 놓으면 튕겨 오름 (안아 주기)

type Props = {
  species: string | null;
  stage: PetStage;
  size: number;
  hungry: boolean;
  name: string;
  // 펫을 만지는 동안 바깥 스크롤을 막는다
  onTouchingChange?: (touching: boolean) => void;
  spriteRef?: React.RefObject<PetSpriteHandle | null>;
};

type Particle = { id: number; x: number; y: number; emoji: string; drift: number; anim: Animated.Value };

const LONG_PRESS_MS = 450;
const TAP_MAX_MS = 280;
const MOVE_SLOP = 10;
const STROKE_PER_HEART = 220; // 이만큼(px) 쓰다듬을 때마다 하트
const COMBO_WINDOW_MS = 1400;
const COMBO_DIZZY = 5;

const pick = <T,>(a: T[]) => a[Math.floor(Math.random() * a.length)];

const LINES = {
  egg: {
    tap: ['톡톡… 안에서 뭔가 움직여요', '똑똑, 누구 있어요?'],
    stroke: ['알이 따뜻해져요', '알이 기분 좋은가 봐요'],
    hug: ['꼭 안아 줬어요', '알이 콩닥콩닥'],
    dizzy: ['알이 데굴데굴…!'],
  },
  pet: {
    head: ['응?', '왜 불러?', '헤헤', '나 불렀어?'],
    tickle: ['히히 간지러워!', '꺄르르', '거기 간지럽단 말이야~'],
    stroke: ['좋아~', '더 쓰다듬어 줘', '기분 최고!', '스르르…'],
    hug: ['포옥…', '따뜻해', '나도 좋아!'],
    dizzy: ['어지러워요~', '빙글빙글…'],
  },
  hungry: ['배고파요…', '밥 주세요…', '꼬르륵…'],
};

export default function PetPlayground({ species, stage, size, hungry, name, onTouchingChange, spriteRef }: Props) {
  const innerRef = useRef<PetSpriteHandle>(null);
  const sprite = spriteRef ?? innerRef;
  const isEgg = stage === 'egg';
  const height = (size * (S + PAD)) / S; // SkinnedPet 캔버스 높이 (점프용 위 여백 포함)
  const rigKey = isEgg ? 'egg' : `${species}_${stage}`;
  const box = useMemo(() => bodyBoxInView(rigKey, size), [rigKey, size]);

  const [particles, setParticles] = useState<Particle[]>([]);
  const [bubble, setBubble] = useState('');
  const bubbleAnim = useRef(new Animated.Value(0)).current;
  const bubbleTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const nextId = useRef(1);

  // 제스처 상태 (렌더와 무관하므로 ref)
  const g = useRef({
    startAt: 0,
    startX: 0,
    startY: 0,
    lastX: 0,
    lastY: 0,
    lastT: 0,
    moved: false,
    squishing: false,
    stroke: 0,
    hearts: 0,
    longTimer: null as ReturnType<typeof setTimeout> | null,
    hugTimer: null as ReturnType<typeof setInterval> | null,
    taps: [] as number[],
  }).current;

  useEffect(
    () => () => {
      if (g.longTimer) clearTimeout(g.longTimer);
      if (g.hugTimer) clearInterval(g.hugTimer);
      if (bubbleTimer.current) clearTimeout(bubbleTimer.current);
    },
    [g],
  );

  const say = (text: string) => {
    setBubble(text);
    bubbleAnim.setValue(0);
    Animated.spring(bubbleAnim, { toValue: 1, friction: 5, tension: 140, useNativeDriver: true }).start();
    if (bubbleTimer.current) clearTimeout(bubbleTimer.current);
    bubbleTimer.current = setTimeout(() => setBubble(''), 1800);
  };

  const burst = (x: number, y: number, emoji: string, count: number) => {
    const born: Particle[] = [];
    for (let i = 0; i < count; i++) {
      born.push({
        id: nextId.current++,
        x: x + (Math.random() - 0.5) * 40,
        y: y + (Math.random() - 0.5) * 20,
        emoji,
        drift: (Math.random() - 0.5) * 50,
        anim: new Animated.Value(0),
      });
    }
    setParticles((prev) => [...prev, ...born].slice(-16));
    born.forEach((p, i) =>
      Animated.timing(p.anim, {
        toValue: 1,
        duration: 1000 + i * 120,
        delay: i * 70,
        easing: Easing.out(Easing.quad),
        useNativeDriver: true,
      }).start(() => setParticles((prev) => prev.filter((q) => q.id !== p.id))),
    );
  };

  // 손가락 위치 → 펫 중심 기준 -1~1
  const lookAt = (x: number, y: number) => {
    const cx = (box[0] + box[2]) / 2;
    const cy = (box[1] + box[3]) / 2;
    sprite.current?.look((x - cx) / ((box[2] - box[0]) / 2 || 1), (y - cy) / ((box[3] - box[1]) / 2 || 1));
  };

  const onBody = (x: number, y: number) =>
    x >= box[0] - 20 && x <= box[2] + 20 && y >= box[1] - 20 && y <= box[3] + 20;
  // 몸 범위 위쪽 45% 는 머리로 본다
  const onHead = (y: number) => y < box[1] + (box[3] - box[1]) * 0.45;

  const handleTap = (x: number, y: number) => {
    const now = Date.now();
    g.taps = [...g.taps.filter((t) => now - t < COMBO_WINDOW_MS), now];
    if (g.taps.length >= COMBO_DIZZY) {
      g.taps = [];
      sprite.current?.play('levelUp');
      burst(x, y - 30, '💫', 4);
      say(pick(isEgg ? LINES.egg.dizzy : LINES.pet.dizzy));
      void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning);
      return;
    }
    void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    if (isEgg) {
      sprite.current?.play('tap');
      if (g.taps.length === 1) say(pick(LINES.egg.tap));
      return;
    }
    if (hungry) {
      sprite.current?.play('tap');
      say(pick(LINES.hungry));
      return;
    }
    if (onHead(y)) {
      sprite.current?.play('tap');
      if (g.taps.length === 1) say(pick(LINES.pet.head));
    } else {
      sprite.current?.play('tickle');
      burst(x, y, '✨', 2);
      if (g.taps.length <= 2) say(pick(LINES.pet.tickle));
    }
  };

  const endTouch = () => {
    if (g.longTimer) clearTimeout(g.longTimer);
    if (g.hugTimer) clearInterval(g.hugTimer);
    g.longTimer = null;
    g.hugTimer = null;
    sprite.current?.release();
    onTouchingChange?.(false);
  };

  const responder = useMemo(
    () =>
      PanResponder.create({
        onStartShouldSetPanResponder: (e) => onBody(e.nativeEvent.locationX, e.nativeEvent.locationY),
        onMoveShouldSetPanResponder: () => false,
        onPanResponderTerminationRequest: () => false,
        onPanResponderGrant: (e) => {
          const { locationX: x, locationY: y } = e.nativeEvent;
          Object.assign(g, { startAt: Date.now(), startX: x, startY: y, lastX: x, lastY: y, lastT: Date.now() });
          Object.assign(g, { moved: false, squishing: false, stroke: 0, hearts: 0 });
          onTouchingChange?.(true);
          lookAt(x, y);
          g.longTimer = setTimeout(() => {
            if (g.moved) return;
            g.squishing = true;
            sprite.current?.squish(true);
            void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
            // 누르고 있는 동안 하트가 몽글몽글
            g.hugTimer = setInterval(() => {
              burst(g.lastX, g.lastY - 20, '💗', 1);
              void Haptics.selectionAsync();
            }, 380);
          }, LONG_PRESS_MS);
        },
        onPanResponderMove: (e) => {
          const { locationX: x, locationY: y } = e.nativeEvent;
          const now = Date.now();
          const d = Math.hypot(x - g.lastX, y - g.lastY);
          if (!g.moved && Math.hypot(x - g.startX, y - g.startY) > MOVE_SLOP && !g.squishing) g.moved = true;
          lookAt(x, y);
          if (g.moved && onBody(x, y)) {
            const speed = d / Math.max(16, now - g.lastT); // px/ms
            sprite.current?.rub(speed * 0.8);
            g.stroke += d;
            if (g.stroke >= STROKE_PER_HEART) {
              g.stroke = 0;
              g.hearts += 1;
              burst(x, y - 20, hungry ? '💧' : '💗', hungry ? 1 : 2);
              void Haptics.selectionAsync();
              if (g.hearts === 3) {
                if (hungry && !isEgg) {
                  say(pick(LINES.hungry));
                } else {
                  sprite.current?.play(isEgg ? 'tap' : 'happy');
                  say(pick(isEgg ? LINES.egg.stroke : LINES.pet.stroke));
                }
              }
            }
          }
          Object.assign(g, { lastX: x, lastY: y, lastT: now });
        },
        onPanResponderRelease: (e) => {
          const { locationX: x, locationY: y } = e.nativeEvent;
          const held = Date.now() - g.startAt;
          if (g.squishing) {
            sprite.current?.squish(false);
            burst(x, y - 30, '💗', 4);
            say(pick(isEgg ? LINES.egg.hug : hungry ? LINES.hungry : LINES.pet.hug));
            void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
          } else if (!g.moved && held < TAP_MAX_MS) {
            handleTap(x, y);
          }
          endTouch();
        },
        onPanResponderTerminate: () => {
          if (g.squishing) sprite.current?.squish(false);
          endTouch();
        },
      }),
    // 펫·배고픔이 바뀌면 반응도 바뀌어야 한다
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [box, hungry, isEgg],
  );

  return (
    <View style={{ width: size, height }} {...responder.panHandlers}>
      <View pointerEvents="none">
        <PetSprite ref={sprite} species={species} stage={stage} size={size} hungry={hungry} />
      </View>

      {particles.map((p) => (
        <Animated.Text
          key={p.id}
          pointerEvents="none"
          style={[
            styles.particle,
            {
              left: p.x - 12,
              top: p.y - 12,
              opacity: p.anim.interpolate({ inputRange: [0, 0.15, 0.7, 1], outputRange: [0, 1, 1, 0] }),
              transform: [
                { translateY: p.anim.interpolate({ inputRange: [0, 1], outputRange: [0, -90] }) },
                { translateX: p.anim.interpolate({ inputRange: [0, 1], outputRange: [0, p.drift] }) },
                { scale: p.anim.interpolate({ inputRange: [0, 0.2, 1], outputRange: [0.4, 1.15, 0.9] }) },
              ],
            },
          ]}
        >
          {p.emoji}
        </Animated.Text>
      ))}

      {bubble !== '' && (
        <Animated.View
          pointerEvents="none"
          accessibilityLiveRegion="polite"
          accessibilityLabel={`${name}: ${bubble}`}
          style={[
            styles.bubble,
            { top: Math.max(0, box[1] - 46), opacity: bubbleAnim, transform: [{ scale: bubbleAnim }] },
          ]}
        >
          <Text style={styles.bubbleText}>{bubble}</Text>
          <View style={styles.bubbleTail} />
        </Animated.View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  particle: { position: 'absolute', fontSize: 22 },
  bubble: {
    position: 'absolute',
    alignSelf: 'center',
    backgroundColor: '#FFFFFF',
    borderRadius: 16,
    paddingHorizontal: 14,
    paddingVertical: 8,
    shadowColor: '#000000',
    shadowOpacity: 0.08,
    shadowRadius: 8,
    shadowOffset: { width: 0, height: 2 },
    elevation: 2,
  },
  bubbleText: { fontSize: 14, fontWeight: '700', color: '#333333' },
  bubbleTail: {
    position: 'absolute',
    bottom: -6,
    alignSelf: 'center',
    width: 12,
    height: 12,
    backgroundColor: '#FFFFFF',
    transform: [{ rotate: '45deg' }],
  },
});

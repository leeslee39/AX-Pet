import * as Haptics from 'expo-haptics';
import { useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, { runOnJS, useAnimatedStyle, useFrameCallback, useSharedValue, type SharedValue } from 'react-native-reanimated';

import { type PetSpriteHandle } from '../PetSprite';
import GamePet from './GamePet';
import type { MiniGameProps } from './types';

const BEAT_S = 0.6; // 분당 100박
const BEATS = 34;
const LEAD_S = 2.4; // 첫 음표까지
const FALL = 210; // 떨어지는 속도(px/초)
const HIT_Y = 300; // 판정선
const BOARD_H = 350;
const PERFECT_S = 0.09;
const GOOD_S = 0.19;
const COLORS = ['#FF8A5C', '#FFC83D', '#6BC5E8'];

type Note = { id: number; at: number; lane: number };
type Judge = { text: string; color: string; n: number };

function makeNotes(): Note[] {
  const notes: Note[] = [];
  let lane = 1;
  for (let b = 0; b < BEATS; b++) {
    if (b % 8 === 7) continue; // 한 마디 쉬기
    lane = (lane + 1 + Math.floor(Math.random() * 2)) % 3;
    notes.push({ id: notes.length, at: LEAD_S + b * BEAT_S, lane });
    if (b > 12 && b % 4 === 2) notes.push({ id: notes.length, at: LEAD_S + (b + 0.5) * BEAT_S, lane: (lane + 1) % 3 }); // 반 박
  }
  return notes;
}

function NoteView({ note, t, hit }: { note: Note; t: SharedValue<number>; hit: boolean }) {
  const style = useAnimatedStyle(() => {
    const y = HIT_Y - (note.at - t.value) * FALL;
    return { transform: [{ translateY: y - 23 }], opacity: hit || y < -40 || y > BOARD_H + 10 ? 0 : 1 };
  });
  return (
    <Animated.View style={[styles.note, { left: `${note.lane * 33.33 + 16.66}%`, backgroundColor: COLORS[note.lane] }, style]}>
      <Text style={styles.noteText}>♪</Text>
    </Animated.View>
  );
}

// 리듬 댄스: 세 줄로 떨어지는 음표가 선에 닿을 때 그 줄을 누른다.
export default function RhythmGame({ pet, onDone }: MiniGameProps) {
  const notes = useMemo(makeNotes, []);
  const end = notes[notes.length - 1].at + 1;
  const t = useSharedValue(0);
  const over = useSharedValue(false);
  const points = useRef(0);
  const hitRef = useRef(new Set<number>());
  const [hit, setHit] = useState<Set<number>>(new Set());
  const [combo, setCombo] = useState(0);
  const [judge, setJudge] = useState<Judge | null>(null);
  const [down, setDown] = useState<number | null>(null);
  const sprite = useRef<PetSpriteHandle>(null);

  const finish = () => {
    const rate = points.current / notes.length;
    onDone(rate >= 0.8 ? 3 : rate >= 0.55 ? 2 : rate >= 0.25 ? 1 : 0);
  };
  useFrameCallback((frame) => {
    if (over.value) return;
    // 화면이 다시 그려질 때마다 프레임 시계가 처음부터 시작하므로 흐른 시간을 직접 더한다
    t.value += Math.min(0.1, (frame.timeSincePreviousFrame ?? 16) / 1000);
    if (t.value > end) {
      over.value = true;
      runOnJS(finish)();
    }
  });

  const press = (lane: number) => {
    setDown(lane);
    const now = t.value;
    let best: Note | null = null;
    for (const n of notes) {
      if (n.lane !== lane || hitRef.current.has(n.id)) continue;
      if (Math.abs(n.at - now) <= GOOD_S && (!best || Math.abs(n.at - now) < Math.abs(best.at - now))) best = n;
    }
    if (!best) {
      setCombo(0);
      return;
    }
    const perfect = Math.abs(best.at - now) <= PERFECT_S;
    points.current += perfect ? 1 : 0.65;
    hitRef.current.add(best.id);
    setHit(new Set(hitRef.current));
    setCombo((c) => c + 1);
    setJudge((j) => ({ text: perfect ? '완벽!' : '좋아!', color: perfect ? '#FF6B2C' : '#5CA85C', n: (j?.n ?? 0) + 1 }));
    void Haptics.impactAsync(perfect ? Haptics.ImpactFeedbackStyle.Medium : Haptics.ImpactFeedbackStyle.Light);
    if (hitRef.current.size % 4 === 0) sprite.current?.play('happy');
  };

  return (
    <View style={styles.root}>
      <View style={styles.head}>
        <GamePet ref={sprite} pet={pet} height={112} walking />
        <View style={styles.info}>
          <Text style={[styles.judge, { color: judge?.color }]}>{judge?.text ?? '준비…'}</Text>
          <Text style={styles.combo}>{combo > 1 ? `${combo} 연속` : ' '}</Text>
        </View>
      </View>
      <View style={styles.board}>
        {[0, 1, 2].map((l) => (
          <View key={l} style={[styles.lane, { left: `${l * 33.33}%` }, down === l && { backgroundColor: `${COLORS[l]}33` }]} />
        ))}
        <View style={styles.line} />
        {notes.map((n) => (
          <NoteView key={n.id} note={n} t={t} hit={hit.has(n.id)} />
        ))}
      </View>
      <View style={styles.pads}>
        {[0, 1, 2].map((l) => (
          <Pressable
            key={l}
            style={[styles.pad, { backgroundColor: COLORS[l] }, down === l && styles.padDown]}
            onPressIn={() => press(l)}
            onPressOut={() => setDown((d) => (d === l ? null : d))}
          >
            <Text style={styles.padText}>♪</Text>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, alignSelf: 'stretch', justifyContent: 'center', gap: 12 },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 14, height: 130 },
  info: { width: 110 },
  judge: { fontSize: 24, fontWeight: '900', color: '#999999' },
  combo: { fontSize: 15, fontWeight: '700', color: '#888888', marginTop: 4 },
  board: { height: BOARD_H, borderRadius: 24, backgroundColor: '#FFFFFF', overflow: 'hidden' },
  lane: { position: 'absolute', top: 0, bottom: 0, width: '33.33%', borderRightWidth: 1, borderRightColor: '#F3ECE6' },
  line: { position: 'absolute', left: 0, right: 0, top: HIT_Y - 3, height: 6, backgroundColor: '#FFD9C7' },
  note: { position: 'absolute', top: 0, width: 46, height: 46, marginLeft: -23, borderRadius: 23, alignItems: 'center', justifyContent: 'center' },
  noteText: { fontSize: 22, fontWeight: '900', color: '#FFFFFF' },
  pads: { flexDirection: 'row', gap: 10 },
  pad: { flex: 1, height: 84, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  padDown: { transform: [{ scale: 0.93 }], opacity: 0.85 },
  padText: { fontSize: 30, fontWeight: '900', color: '#FFFFFF' },
});

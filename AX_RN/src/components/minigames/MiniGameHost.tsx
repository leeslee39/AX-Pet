import * as Haptics from 'expo-haptics';
import { useEffect, useRef, useState, type ComponentType } from 'react';
import { Animated, Modal, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import type { GameId, PetState } from '../../api/gameApi';
import { dismissGame, reportGame, type ActiveGame } from '../../game/walkEngine';
import { type PetSpriteHandle } from '../PetSprite';
import CatchGame from './CatchGame';
import DashGame from './DashGame';
import FetchGame from './FetchGame';
import FreezeGame from './FreezeGame';
import GamePet from './GamePet';
import HideGame from './HideGame';
import RhythmGame from './RhythmGame';
import type { MiniGameProps } from './types';

type Spec = {
  Component: ComponentType<MiniGameProps>;
  icon: string;
  how: string; // 시작 전에 보여주는 한 줄 조작법
  needS: number; // 끝까지 하는 데 걸리는 시간. 남은 시간이 이보다 짧으면 시작할 수 없다
};

export const MINI_GAMES: Record<GameId, Spec> = {
  dash: { Component: DashGame, icon: '🏃', how: '화면을 톡 눌러 점프! 장애물은 피하고 산딸기는 먹어요.', needS: 30 },
  hide: { Component: HideGame, icon: '🌳', how: '펫이 숨은 덤불을 눈으로 쫓아가 찾아보세요.', needS: 40 },
  rhythm: { Component: RhythmGame, icon: '🎵', how: '음표가 선에 닿을 때 같은 색 버튼을 눌러요.', needS: 35 },
  freeze: { Component: FreezeGame, icon: '🌺', how: '버튼을 누르면 다가가요. 펫이 돌아보면 바로 손을 떼세요!', needS: 48 },
  fetch: { Component: FetchGame, icon: '⚾', how: '움직이는 펫 쪽으로 공을 쓸어 올려 던져요.', needS: 25 },
  catch: { Component: CatchGame, icon: '🍪', how: '펫이 가장 높이 뛰었을 때 간식을 던져요.', needS: 25 },
};

const CHEERS = ['아쉬워요, 그래도 즐거웠어요!', '잘했어요!', '멋져요!', '완벽해요!'];

type Phase = { name: 'ready' } | { name: 'count'; n: number } | { name: 'play' } | { name: 'result'; stars: number };

// 게임 한 판: 조작법 → 3·2·1 → 게임 → 별 결과. 별이 정해지면 onFinish 로 알린다.
export function MiniGamePlay({ game, title, pet, onFinish, onQuit }: {
  game: GameId;
  title: string;
  pet: PetState;
  onFinish: (stars: number) => void;
  onQuit: () => void;
}) {
  const spec = MINI_GAMES[game];
  const [phase, setPhase] = useState<Phase>({ name: 'ready' });
  const pop = useRef(new Animated.Value(0)).current;
  const sprite = useRef<PetSpriteHandle>(null);

  useEffect(() => {
    if (phase.name === 'count') {
      void Haptics.selectionAsync();
      pop.setValue(0);
      Animated.spring(pop, { toValue: 1, friction: 5, useNativeDriver: true }).start();
      const t = setTimeout(() => setPhase(phase.n > 1 ? { name: 'count', n: phase.n - 1 } : { name: 'play' }), 700);
      return () => clearTimeout(t);
    }
    if (phase.name === 'result') {
      const t = setTimeout(() => sprite.current?.play(phase.stars ? 'happy' : 'tap'), 300);
      return () => clearTimeout(t);
    }
  }, [phase, pop]);

  return (
    <View style={styles.play}>
      <Text style={styles.playTitle}>{title}</Text>
      {phase.name === 'ready' && (
        <View style={styles.middle}>
          <Text style={styles.bigIcon}>{spec.icon}</Text>
          <GamePet pet={pet} height={170} />
          <Text style={styles.how}>{spec.how}</Text>
          <TouchableOpacity style={[styles.button, styles.wide]} onPress={() => setPhase({ name: 'count', n: 3 })} activeOpacity={0.85}>
            <Text style={styles.buttonText}>시작!</Text>
          </TouchableOpacity>
        </View>
      )}
      {phase.name === 'count' && (
        <View style={styles.middle}>
          <Animated.Text style={[styles.count, { transform: [{ scale: pop }] }]}>{phase.n}</Animated.Text>
        </View>
      )}
      {phase.name === 'play' && <spec.Component pet={pet} onDone={(stars) => setPhase({ name: 'result', stars })} />}
      {phase.name === 'result' && (
        <View style={styles.middle}>
          <View style={styles.stars}>
            {[0, 1, 2].map((i) => (
              <Text key={i} style={[styles.star, i === 1 && { marginTop: -18 }, i >= phase.stars && styles.starOff]}>★</Text>
            ))}
          </View>
          <GamePet ref={sprite} pet={pet} height={170} />
          <Text style={styles.cheer}>{CHEERS[phase.stars]}</Text>
          <TouchableOpacity style={[styles.button, styles.wide]} onPress={() => onFinish(phase.stars)} activeOpacity={0.85}>
            <Text style={styles.buttonText}>보상 받기</Text>
          </TouchableOpacity>
        </View>
      )}
      {phase.name !== 'result' && (
        <TouchableOpacity onPress={onQuit} hitSlop={12}>
          <Text style={styles.link}>그만하기</Text>
        </TouchableOpacity>
      )}
    </View>
  );
}

type Props = { game: ActiveGame; stopped: boolean; pet: PetState; onError: (message: string) => void };

// 산책 중 미니게임 제안 카드. key={play_id} 로 게임마다 새로 만든다.
export default function MiniGameHost({ game, stopped, pet, onError }: Props) {
  const [now, setNow] = useState(Date.now());
  const [playing, setPlaying] = useState(false);
  const spec: Spec | undefined = MINI_GAMES[game.game];
  const left = Math.max(0, Math.round(game.limit_s - (now - game.offeredAt) / 1000));

  useEffect(() => {
    void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning);
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, []);

  // 제안을 놓쳤거나 이 앱이 모르는 게임이면 조용히 닫는다
  const tooLate = !playing && (!spec || left < spec.needS);
  useEffect(() => {
    if (tooLate) dismissGame();
  }, [tooLate]);

  const finish = async (stars: number) => {
    setPlaying(false);
    try {
      await reportGame(game.play_id, stars);
    } catch (e) {
      dismissGame();
      onError(e instanceof Error ? e.message : '게임 결과를 보내지 못했어요.');
    }
  };

  if (!spec) return null;
  const mustStop = game.needs_stop && !stopped;
  return (
    <>
      <View style={styles.card}>
        <View style={styles.head}>
          <Text style={styles.title}>{spec.icon} {game.title}</Text>
          <Text style={styles.time}>{left}초</Text>
        </View>
        <Text style={styles.message}>{game.message}</Text>
        <TouchableOpacity
          style={[styles.button, mustStop && styles.buttonOff]}
          onPress={() => setPlaying(true)}
          disabled={mustStop}
          activeOpacity={0.85}
        >
          <Text style={styles.buttonText}>{mustStop ? '안전한 곳에 멈춰 서면 시작할 수 있어요' : '같이 놀기'}</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={dismissGame}>
          <Text style={styles.link}>다음에 할게요</Text>
        </TouchableOpacity>
      </View>
      <Modal visible={playing} animationType="fade" onRequestClose={dismissGame}>
        <MiniGamePlay game={game.game} title={game.title} pet={pet} onFinish={(s) => void finish(s)} onQuit={dismissGame} />
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: '#FFFFFF', borderRadius: 22, padding: 16, gap: 10, borderWidth: 2, borderColor: '#FF6B2C' },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontSize: 17, fontWeight: '800', color: '#111111' },
  time: { fontSize: 15, fontWeight: '700', color: '#FF6B2C', fontVariant: ['tabular-nums'] },
  message: { fontSize: 14, color: '#555555', lineHeight: 20 },
  button: { backgroundColor: '#FF6B2C', borderRadius: 14, paddingVertical: 14, alignItems: 'center' },
  wide: { alignSelf: 'stretch', marginHorizontal: 16, marginTop: 12, paddingVertical: 17, borderRadius: 18 },
  buttonOff: { backgroundColor: '#D9D2CC' },
  buttonText: { fontSize: 16, fontWeight: '800', color: '#FFFFFF' },
  link: { fontSize: 13, color: '#888888', textAlign: 'center', textDecorationLine: 'underline' },
  play: { flex: 1, backgroundColor: '#FFF9F4', paddingTop: 72, paddingBottom: 40, paddingHorizontal: 20 },
  playTitle: { fontSize: 21, fontWeight: '800', color: '#111111', textAlign: 'center' },
  middle: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 10 },
  bigIcon: { fontSize: 54 },
  how: { fontSize: 16, color: '#555555', textAlign: 'center', lineHeight: 24, paddingHorizontal: 16 },
  count: { fontSize: 130, fontWeight: '900', color: '#FF6B2C' },
  stars: { flexDirection: 'row', gap: 8 },
  star: { fontSize: 64, color: '#FFB52E' },
  starOff: { color: '#E8E1DA' },
  cheer: { fontSize: 21, fontWeight: '800', color: '#333333' },
});

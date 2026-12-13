import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Animated, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { hatchPet } from '../api/gameApi';
import PetSprite from '../components/PetSprite';
import { EGG_IMAGE } from '../game/petImages';
import { EGG_RIVE } from '../game/petRive';
import { STAGES } from '../game/stages';

type Props = {
  userId: string;
  personaText: string;
  onDone: () => void;
};

type Phase = 'ready' | 'receiving' | 'received' | 'error';

const HATCH_LEVEL = STAGES.find((s) => s.stage === 'hatching')?.minLevel ?? 3;

// 페르소나 분석 직후: 페르소나를 닮은 알을 받는다. 종은 부화(반쯤 부화 단계) 때 공개.
export default function HatchScreen({ userId, personaText, onDone }: Props) {
  const [phase, setPhase] = useState<Phase>('ready');
  const [error, setError] = useState('');
  const wobble = useRef(new Animated.Value(0)).current;
  const drop = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(wobble, { toValue: 1, duration: 140, useNativeDriver: true }),
        Animated.timing(wobble, { toValue: -1, duration: 280, useNativeDriver: true }),
        Animated.timing(wobble, { toValue: 0, duration: 140, useNativeDriver: true }),
        Animated.delay(phase === 'receiving' ? 0 : 1400),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [phase, wobble]);

  const handleReceive = async () => {
    setPhase('receiving');
    try {
      // 서버 응답이 빨라도 연출은 최소 1.2초 보여준다.
      await Promise.all([hatchPet(userId, personaText || null), new Promise((r) => setTimeout(r, 1200))]);
      setPhase('received');
      drop.setValue(0);
      Animated.spring(drop, { toValue: 1, friction: 4, useNativeDriver: true }).start();
    } catch (e) {
      setError(e instanceof Error ? e.message : '알을 받지 못했어요.');
      setPhase('error');
    }
  };

  // Rive 알이나 PNG 알(SkinnedPet)이 있으면 흔들림은 그쪽이 담당한다.
  const rotate = EGG_RIVE || EGG_IMAGE ? '0deg' : wobble.interpolate({ inputRange: [-1, 1], outputRange: ['-10deg', '10deg'] });
  const scale = phase === 'received' ? drop.interpolate({ inputRange: [0, 1], outputRange: [0.6, 1] }) : 1;

  return (
    <View style={styles.container}>
      <StatusBar style="dark" />
      <Text style={styles.title}>{phase === 'received' ? '알을 받았어요!' : '나를 닮은 알이 도착했어요'}</Text>
      <Text style={styles.sub}>
        {phase === 'received'
          ? `간식을 먹이고 함께 걸으면 알이 자라요.\nLv.${HATCH_LEVEL}이 되면 껍질이 깨지면서 정체가 드러나요!`
          : '방금 만든 페르소나를 닮은 펫이 이 안에 있어요.\n16종 중 어떤 친구일지는 부화할 때 알 수 있어요.'}
      </Text>

      <Animated.View style={[styles.stage, { transform: [{ rotate }, { scale }] }]}>
        <PetSprite species={null} stage="egg" size={220} />
      </Animated.View>

      {phase === 'error' && <Text style={styles.error}>{error}</Text>}

      {phase === 'received' ? (
        <TouchableOpacity style={styles.button} onPress={onDone} activeOpacity={0.85}>
          <Text style={styles.buttonText}>함께 시작하기</Text>
        </TouchableOpacity>
      ) : (
        <TouchableOpacity
          style={[styles.button, phase === 'receiving' && styles.buttonDisabled]}
          onPress={handleReceive}
          disabled={phase === 'receiving'}
          activeOpacity={0.85}
        >
          {phase === 'receiving' ? (
            <ActivityIndicator color="#FFFFFF" />
          ) : (
            <Text style={styles.buttonText}>{phase === 'error' ? '다시 시도' : '알 받기'}</Text>
          )}
        </TouchableOpacity>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#FFF9F4',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 28,
    gap: 18,
  },
  title: { fontSize: 22, fontWeight: '800', color: '#111111', textAlign: 'center' },
  sub: { fontSize: 14, color: '#777777', textAlign: 'center', lineHeight: 21 },
  stage: { height: 240, alignItems: 'center', justifyContent: 'center' },
  error: { fontSize: 13, color: '#D64545' },
  button: {
    alignSelf: 'stretch',
    backgroundColor: '#FF6B2C',
    borderRadius: 16,
    paddingVertical: 16,
    alignItems: 'center',
    marginTop: 12,
  },
  buttonDisabled: { opacity: 0.7 },
  buttonText: { fontSize: 16, fontWeight: '700', color: '#FFFFFF' },
});

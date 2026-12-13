import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef } from 'react';
import {
  Animated,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';

const PERSONA_ICONS: Record<string, string> = {
  '동기 유형': '🎯',
  '행동 패턴': '🔄',
  '사회적 성향': '👥',
  '스트레스 대처': '🧘',
  '자기 인식 장벽': '🚧',
  '목표 스타일': '🗺️',
  '직업 및 생활패턴': '💼',
  '코칭 접근법 권장': '💡',
  '특이사항': '📌',
};

type Props = {
  status: 'analyzing' | 'done';
  text: string;
  onContinue: () => void;
};

export default function PersonaScreen({ status, text, onContinue }: Props) {
  const dot1 = useRef(new Animated.Value(0.2)).current;
  const dot2 = useRef(new Animated.Value(0.2)).current;
  const dot3 = useRef(new Animated.Value(0.2)).current;

  useEffect(() => {
    const anim = (dot: Animated.Value, delay: number) =>
      Animated.loop(
        Animated.sequence([
          Animated.delay(delay),
          Animated.timing(dot, { toValue: 1, duration: 400, useNativeDriver: true }),
          Animated.timing(dot, { toValue: 0.2, duration: 400, useNativeDriver: true }),
        ]),
      );
    const loop = Animated.parallel([anim(dot1, 0), anim(dot2, 160), anim(dot3, 320)]);
    loop.start();
    return () => loop.stop();
  }, [dot1, dot2, dot3]);

  if (status === 'analyzing') {
    return (
      <View style={styles.container}>
        <StatusBar style="dark" />
        <View style={styles.analyzingBox}>
          <Text style={styles.analyzingTitle}>페르소나를 분석하고 있어요</Text>
          <Text style={styles.analyzingSub}>대화 내용을 바탕으로 맞춤 분석 중입니다</Text>
          <View style={styles.dots}>
            {[dot1, dot2, dot3].map((dot, i) => (
              <Animated.View key={i} style={[styles.dot, { opacity: dot }]} />
            ))}
          </View>
        </View>
      </View>
    );
  }

  const lines = text.split('\n').filter((l) => l.trim());

  return (
    <View style={styles.container}>
      <StatusBar style="dark" />
      <View style={styles.header}>
        <View style={styles.headerDot} />
        <Text style={styles.headerTitle}>페르소나 분석 완료</Text>
      </View>

      <ScrollView contentContainerStyle={styles.body}>
        {lines.map((line, i) => {
          const colonIdx = line.indexOf(':');
          if (colonIdx === -1) return null;
          const label = line.slice(0, colonIdx).trim();
          const value = line.slice(colonIdx + 1).trim();
          const icon = PERSONA_ICONS[label] ?? '•';
          return (
            <View key={i} style={styles.row}>
              <Text style={styles.rowLabel}>
                {icon} {label}
              </Text>
              <Text style={styles.rowValue}>{value}</Text>
            </View>
          );
        })}
      </ScrollView>

      <View style={styles.footer}>
        <TouchableOpacity style={styles.continueButton} onPress={onContinue} activeOpacity={0.85}>
          <Text style={styles.continueText}>계속</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFFFFF' },

  // analyzing
  analyzingBox: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 14, paddingHorizontal: 32 },
  analyzingTitle: { fontSize: 20, fontWeight: '700', color: '#FF6B2C' },
  analyzingSub: { fontSize: 14, color: '#888888', textAlign: 'center' },
  dots: { flexDirection: 'row', gap: 8, marginTop: 8 },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: '#FF6B2C' },

  // result
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingTop: 64,
    paddingBottom: 16,
    paddingHorizontal: 24,
    borderBottomWidth: 1,
    borderBottomColor: '#F0F0F0',
  },
  headerDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: '#FF6B2C' },
  headerTitle: { fontSize: 17, fontWeight: '700', color: '#111111' },
  body: { padding: 24, gap: 16 },
  row: { gap: 4 },
  rowLabel: { fontSize: 13, fontWeight: '600', color: '#888888' },
  rowValue: { fontSize: 15, color: '#111111', lineHeight: 22 },
  footer: {
    paddingHorizontal: 24,
    paddingTop: 12,
    paddingBottom: 32,
    borderTopWidth: 1,
    borderTopColor: '#F0F0F0',
  },
  continueButton: {
    backgroundColor: '#FF6B2C',
    borderRadius: 16,
    paddingVertical: 16,
    alignItems: 'center',
  },
  continueText: { fontSize: 16, fontWeight: '700', color: '#FFFFFF' },
});

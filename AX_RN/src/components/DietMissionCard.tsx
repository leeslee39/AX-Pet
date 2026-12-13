import { useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { verifyDietMission, type DietMission, type DietMissionResult } from '../api/dietApi';
import FoodCameraModal from './FoodCameraModal';

const CATEGORY_ICONS: Record<string, string> = {
  vegetables: '🥗',
  protein: '🍗',
  fruit: '🍎',
  wholegrain: '🌾',
  low_sugar: '🚫🍬',
  home_cooked: '🍚',
  hydration: '💧',
};

type Props = {
  userId: string;
  mission: DietMission;
  result: DietMissionResult;
  onResult: (result: DietMissionResult) => void;
};

export default function DietMissionCard({ userId, mission, result, onResult }: Props) {
  const [cameraOpen, setCameraOpen] = useState(false);
  const [verifying, setVerifying] = useState(false);

  const icon = CATEGORY_ICONS[mission.category] ?? '🍽';
  const success = result.status === 'success';
  const failed = result.status === 'fail';

  const handleCapture = async (uri: string) => {
    setCameraOpen(false);
    setVerifying(true);
    try {
      const res = await verifyDietMission(userId, uri);
      if (res) {
        onResult({
          status: res.success ? 'success' : 'fail',
          detected_food: res.detected_food,
          confidence: res.confidence,
          reason: res.reason,
          attempts: res.attempts,
        });
      } else {
        onResult({
          status: 'fail',
          detected_food: null,
          confidence: null,
          reason: '판정 요청에 실패했어요. 잠시 후 다시 시도해 주세요.',
          attempts: result.attempts,
        });
      }
    } finally {
      setVerifying(false);
    }
  };

  return (
    <View style={[styles.card, success && styles.cardSuccess, failed && styles.cardFail]}>
      <View style={styles.header}>
        <Text style={styles.icon}>{icon}</Text>
        <View style={{ flex: 1 }}>
          <Text style={styles.label}>오늘의 식습관 미션</Text>
          <Text style={styles.title}>{mission.title}</Text>
        </View>
        {success && <Text style={styles.badge}>✓ 성공</Text>}
      </View>

      {mission.description ? <Text style={styles.desc}>{mission.description}</Text> : null}

      {mission.examples && mission.examples.length > 0 && !success && (
        <View style={styles.examples}>
          {mission.examples.map((ex, i) => (
            <View key={i} style={styles.exChip}>
              <Text style={styles.exChipText}>{ex}</Text>
            </View>
          ))}
        </View>
      )}

      {/* 판정 결과 */}
      {(success || failed) && result.reason ? (
        <View style={[styles.resultBox, success ? styles.resultOk : styles.resultBad]}>
          {result.detected_food ? (
            <Text style={styles.detected}>인식된 음식: {result.detected_food}</Text>
          ) : null}
          <Text style={[styles.reason, success ? styles.reasonOk : styles.reasonBad]}>
            {result.reason}
          </Text>
        </View>
      ) : null}

      {/* 액션 버튼 */}
      {success ? (
        <Text style={styles.doneText}>오늘 미션을 완료했어요 🎉</Text>
      ) : verifying ? (
        <View style={styles.verifying}>
          <ActivityIndicator color="#FF6B2C" />
          <Text style={styles.verifyingText}>사진을 판정하고 있어요…</Text>
        </View>
      ) : (
        <TouchableOpacity style={styles.shootBtn} onPress={() => setCameraOpen(true)} activeOpacity={0.85}>
          <Text style={styles.shootIcon}>📸</Text>
          <Text style={styles.shootText}>{failed ? '다시 찍어 인증하기' : '먹은 음식 인증하기'}</Text>
        </TouchableOpacity>
      )}

      <FoodCameraModal
        visible={cameraOpen}
        missionTitle={mission.title}
        onClose={() => setCameraOpen(false)}
        onCapture={handleCapture}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: '#FAFAFA',
    borderRadius: 16,
    borderWidth: 1.5,
    borderColor: '#EEEEEE',
    padding: 16,
    gap: 12,
  },
  cardSuccess: { borderColor: '#FF6B2C', backgroundColor: '#FFF8F5' },
  cardFail: { borderColor: '#FFD9C7' },
  header: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  icon: { fontSize: 22 },
  label: { fontSize: 11, fontWeight: '600', color: '#AAAAAA', textTransform: 'uppercase' },
  title: { fontSize: 16, fontWeight: '700', color: '#222222', marginTop: 1 },
  badge: { fontSize: 13, fontWeight: '700', color: '#FF6B2C' },
  desc: { fontSize: 14, color: '#555555', lineHeight: 20 },
  examples: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  exChip: { backgroundColor: '#F0F0F0', borderRadius: 20, paddingHorizontal: 12, paddingVertical: 5 },
  exChipText: { fontSize: 13, color: '#444444', fontWeight: '500' },

  resultBox: { borderRadius: 12, padding: 12, gap: 4 },
  resultOk: { backgroundColor: '#FFF3EE' },
  resultBad: { backgroundColor: '#FFF6F2' },
  detected: { fontSize: 12, color: '#888888', fontWeight: '600' },
  reason: { fontSize: 14, lineHeight: 20 },
  reasonOk: { color: '#FF6B2C', fontWeight: '600' },
  reasonBad: { color: '#B26A4E' },

  doneText: { fontSize: 14, color: '#FF6B2C', fontWeight: '700', textAlign: 'center' },
  verifying: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, paddingVertical: 8 },
  verifyingText: { fontSize: 14, color: '#888888' },

  shootBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    backgroundColor: '#FF6B2C',
    borderRadius: 24,
    paddingVertical: 14,
  },
  shootIcon: { fontSize: 18 },
  shootText: { fontSize: 15, fontWeight: '700', color: '#FFFFFF' },
});

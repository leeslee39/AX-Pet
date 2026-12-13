import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';
import {
  ActivityIndicator,
  Image,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';

import { permissionAdapter, type PermissionResult } from '../permissions';

type PermissionItem = {
  icon: string;
  label: string;
  desc: string;
  key: 'location' | 'health';
};

const permissionItems: PermissionItem[] = [
  {
    icon: '📍',
    label: '위치 (GPS)',
    desc: '현재 위치 기반 활동 분석에 사용됩니다',
    key: 'location',
  },
  {
    icon: '❤️',
    label: 'Health Connect 데이터',
    desc: '걸음 수, 칼로리, 운동 시간, 이동 거리를 읽습니다',
    key: 'health',
  },
];

type PermissionState = Record<PermissionItem['key'], PermissionResult | 'pending'>;

type Props = {
  onComplete: () => void;
};

export default function PermissionScreen({ onComplete }: Props) {
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<PermissionState>({
    location: 'pending',
    health: 'pending',
  });

  const handleAllow = async () => {
    setLoading(true);
    try {
      const locationResult = await permissionAdapter.requestLocationPermission();
      setResults((prev) => ({ ...prev, location: locationResult }));

      const healthResult = await permissionAdapter.requestHealthPermission();
      setResults((prev) => ({ ...prev, health: healthResult }));
    } catch {
      // permissions partially failed — proceed anyway
    }
    setLoading(false);
    onComplete();
  };

  const statusColor = (result: PermissionResult | 'pending') => {
    if (result === 'granted') return '#34C759';
    if (result === 'denied') return '#FF3B30';
    return '#C7C7CC';
  };

  const statusLabel = (result: PermissionResult | 'pending') => {
    if (result === 'granted') return '허용됨';
    if (result === 'denied') return '거부됨';
    if (result === 'unavailable') return '지원 안 됨';
    return '';
  };

  return (
    <View style={styles.container}>
      <StatusBar style="dark" />

      <View style={styles.header}>
        <Image
          source={require('../../assets/logo/logo.png')}
          style={styles.logo}
          resizeMode="contain"
        />
        <Text style={styles.title}>건강 데이터 접근 권한</Text>
        <Text style={styles.subtitle}>
          더 나은 건강 인사이트를 위해{'\n'}아래 데이터 접근을 허용해 주세요
        </Text>
      </View>

      <View style={styles.permissionList}>
        {permissionItems.map((item) => (
          <View key={item.key} style={styles.permissionItem}>
            <Text style={styles.permissionIcon}>{item.icon}</Text>
            <View style={styles.permissionText}>
              <Text style={styles.permissionLabel}>{item.label}</Text>
              <Text style={styles.permissionDesc}>{item.desc}</Text>
            </View>
            {results[item.key] !== 'pending' && (
              <Text style={[styles.statusBadge, { color: statusColor(results[item.key]) }]}>
                {statusLabel(results[item.key])}
              </Text>
            )}
          </View>
        ))}
      </View>

      <View style={styles.footer}>
        <TouchableOpacity
          style={[styles.allowButton, loading && styles.allowButtonDisabled]}
          onPress={handleAllow}
          activeOpacity={0.85}
          disabled={loading}
        >
          {loading ? (
            <ActivityIndicator color="#FFFFFF" />
          ) : (
            <Text style={styles.allowButtonText}>허용하고 시작하기</Text>
          )}
        </TouchableOpacity>
        <Text style={styles.privacyNote}>
          수집된 데이터는 개인 건강 분석에만 사용됩니다
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#FFFFFF',
    paddingHorizontal: 28,
    paddingTop: 72,
    paddingBottom: 48,
  },
  header: {
    alignItems: 'center',
    marginBottom: 48,
  },
  logo: {
    width: 80,
    height: 80,
    tintColor: '#FF6B2C',
    marginBottom: 24,
  },
  title: {
    fontSize: 22,
    fontWeight: '700',
    color: '#111111',
    marginBottom: 12,
  },
  subtitle: {
    fontSize: 15,
    color: '#888888',
    textAlign: 'center',
    lineHeight: 22,
  },
  permissionList: {
    flex: 1,
    gap: 16,
  },
  permissionItem: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#F8F8F8',
    borderRadius: 16,
    padding: 18,
    gap: 16,
  },
  permissionIcon: {
    fontSize: 28,
  },
  permissionText: {
    flex: 1,
    gap: 2,
  },
  permissionLabel: {
    fontSize: 16,
    fontWeight: '600',
    color: '#111111',
  },
  permissionDesc: {
    fontSize: 13,
    color: '#999999',
  },
  statusBadge: {
    fontSize: 13,
    fontWeight: '600',
  },
  footer: {
    gap: 14,
    alignItems: 'center',
  },
  allowButton: {
    width: '100%',
    backgroundColor: '#FF6B2C',
    borderRadius: 16,
    paddingVertical: 18,
    alignItems: 'center',
  },
  allowButtonDisabled: {
    opacity: 0.6,
  },
  allowButtonText: {
    fontSize: 17,
    fontWeight: '700',
    color: '#FFFFFF',
  },
  privacyNote: {
    fontSize: 12,
    color: '#BBBBBB',
    textAlign: 'center',
  },
});

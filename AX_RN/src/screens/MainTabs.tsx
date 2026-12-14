import { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { getGameState, type GameState, type PetState } from '../api/gameApi';
import StageUpModal from '../components/StageUpModal';
import { isWalking, onPetPatch, restoreWalk } from '../game/walkEngine';
import { STAGES } from '../game/stages';
import CoachingScreen from './CoachingScreen';
import MapScreen from './MapScreen';
import PetScreen from './PetScreen';

type Tab = 'map' | 'pet' | 'coaching';

const TABS: { key: Tab; label: string; icon: string }[] = [
  { key: 'map', label: '지도', icon: '🗺️' },
  { key: 'pet', label: '내 펫', icon: '🐾' },
  { key: 'coaching', label: '코칭', icon: '🏃' },
];

const EMPTY_GAME: GameState = { pet: null, inventory: [], rewards_today: [], collection: [], can_adopt_next: false };

type Props = { userId: string };

const stageIndex = (p: PetState) => STAGES.findIndex((s) => s.stage === p.stage);

// 메인 화면: 지도 / 펫 / 코칭 탭. 세 화면을 모두 띄워 두고 보이는 것만 바꿔
// 지도 위치 추적·코칭 상태가 탭 전환 때 초기화되지 않게 한다.
export default function MainTabs({ userId }: Props) {
  const [tab, setTab] = useState<Tab>('map');
  const [game, setGame] = useState<GameState>(EMPTY_GAME);
  const [celebrate, setCelebrate] = useState<PetState | null>(null);

  // 먹이기·줍기로 상태가 바뀔 때 성장 단계가 올랐으면 축하 화면을 띄운다.
  // (펫을 교대하거나 새 알을 들이면 종이 바뀌므로 축하하지 않는다)
  const handleGameChange = useCallback((next: GameState) => {
    setGame((prev) => {
      if (prev.pet && next.pet && prev.pet.species === next.pet.species && stageIndex(next.pet) > stageIndex(prev.pet)) {
        setCelebrate(next.pet);
      }
      return next;
    });
  }, []);

  // 산책 중에는 서버가 위치 보고에 답하며 펫·가방을 바꾼다. 앱이 꺼졌다 켜졌으면 하던 산책을 이어 간다.
  useEffect(() => {
    if (userId) restoreWalk(userId).catch((e) => console.log('[MainTabs] 산책 복구 실패:', e));
    return onPetPatch(({ pet, inventory }) =>
      setGame((prev) => {
        // 미니게임 창이 닫힌 뒤에 축하 화면이 뜨도록 잠깐 기다린다 (iOS는 창 두 개를 동시에 못 띄운다)
        if (prev.pet && pet && stageIndex(pet) > stageIndex(prev.pet)) setTimeout(() => setCelebrate(pet), 800);
        return { ...prev, pet: pet ?? prev.pet, inventory: inventory ?? prev.inventory };
      }),
    );
  }, [userId]);

  const refreshGame = useCallback(async () => {
    if (!userId) return;
    try {
      setGame(await getGameState(userId));
    } catch (e) {
      console.log('[MainTabs] game state load 실패:', e);
    }
  }, [userId]);

  // 탭을 바꿀 때마다 최신 상태로 (코칭 완료 보상 등 서버에서 바뀐 값 반영)
  useEffect(() => {
    void refreshGame();
  }, [tab, refreshGame]);

  const screen = (key: Tab, node: React.ReactNode) => (
    <View style={[StyleSheet.absoluteFill, tab !== key && styles.hidden]} pointerEvents={tab === key ? 'auto' : 'none'}>
      {node}
    </View>
  );

  return (
    <View style={styles.root}>
      <View style={styles.content}>
        {screen('map', <MapScreen
            userId={userId}
            active={tab === 'map'}
            game={game}
            onGameChange={handleGameChange}
            onOpenCoaching={() => setTab('coaching')}
          />)}
        {screen('pet', <PetScreen userId={userId} game={game} onGameChange={handleGameChange} onRefresh={refreshGame} />)}
        {screen('coaching', <CoachingScreen userId={userId} active />)}
      </View>

      <StageUpModal
        pet={celebrate}
        onClose={() => {
          setCelebrate(null);
          if (!isWalking()) setTab('pet'); // 산책 중이면 지도에 그대로 둔다
        }}
      />

      <View style={styles.tabBar}>
        {TABS.map((t) => {
          const selected = tab === t.key;
          return (
            <TouchableOpacity key={t.key} style={styles.tabItem} onPress={() => setTab(t.key)} activeOpacity={0.7}>
              <Text style={[styles.tabIcon, !selected && styles.dim]}>{t.icon}</Text>
              <Text style={[styles.tabLabel, selected && styles.tabLabelSelected]}>{t.label}</Text>
            </TouchableOpacity>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#FFFFFF' },
  content: { flex: 1 },
  hidden: { opacity: 0 },
  tabBar: {
    flexDirection: 'row',
    borderTopWidth: 1,
    borderTopColor: '#F0EAE4',
    backgroundColor: '#FFFFFF',
    paddingTop: 8,
    paddingBottom: 28,
  },
  tabItem: { flex: 1, alignItems: 'center', gap: 2 },
  tabIcon: { fontSize: 22 },
  dim: { opacity: 0.45 },
  tabLabel: { fontSize: 11, fontWeight: '600', color: '#AAAAAA' },
  tabLabelSelected: { color: '#FF6B2C' },
});

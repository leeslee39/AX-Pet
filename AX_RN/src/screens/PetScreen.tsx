import { StatusBar } from 'expo-status-bar';
import { useRef, useState } from 'react';
import { RefreshControl, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { useItem, type GameState, type InventoryEntry } from '../api/gameApi';
import PetCollection from '../components/PetCollection';
import PetPlayground from '../components/PetPlayground';
import { type PetSpriteHandle } from '../components/PetSprite';
import { EFFECT_LABELS, ITEM_ORDER, itemIcon } from '../game/items';
import { nextStage, stageLabel, type PetStage } from '../game/stages';

type Props = {
  userId: string;
  game: GameState;
  onGameChange: (next: GameState) => void;
  onRefresh: () => Promise<void>;
};

const StatBar = ({ label, value, max, color }: { label: string; value: number; max: number; color: string }) => (
  <View style={styles.stat}>
    <View style={styles.statHeader}>
      <Text style={styles.statLabel}>{label}</Text>
      <Text style={styles.statValue}>
        {value}
        {max ? ` / ${max}` : ''}
      </Text>
    </View>
    <View style={styles.barTrack}>
      <View style={[styles.barFill, { width: `${max ? Math.min(100, (value / max) * 100) : 100}%`, backgroundColor: color }]} />
    </View>
  </View>
);

// 단계가 올랐을 때 보여줄 문구
export const stageUpMessage = (stage: PetStage, name: string) =>
  ({
    egg: '',
    hatching: `알에 금이 갔어요! ${name}(이)가 얼굴을 내밀었어요`,
    baby: `${name}(이)가 알을 완전히 깨고 나왔어요!`,
    adult: `${name}(이)가 늠름한 성체가 되었어요!`,
  })[stage];

const effectText = (item: InventoryEntry) =>
  Object.entries(item.effects)
    .map(([k, v]) => `${EFFECT_LABELS[k] ?? k} +${v}`)
    .join(' · ');

export default function PetScreen({ userId, game, onGameChange, onRefresh }: Props) {
  const [busyItem, setBusyItem] = useState<string | null>(null);
  const [toast, setToast] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [touchingPet, setTouchingPet] = useState(false); // 펫을 만지는 동안 스크롤 멈춤
  const sprite = useRef<PetSpriteHandle>(null);
  const pet = game.pet;

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(''), 2200);
  };

  const feed = async (item: InventoryEntry) => {
    setBusyItem(item.item_id);
    try {
      const res = await useItem(userId, item.item_id);
      onGameChange(res);
      sprite.current?.play(res.level_ups > 0 ? 'levelUp' : item.kind === 'toy' ? 'happy' : 'eat');
      const stageMsg = res.stage_up && res.pet ? stageUpMessage(res.stage_up, res.pet.name) : '';
      showToast(stageMsg || (res.level_ups > 0 ? `레벨 업! Lv.${res.pet?.level}` : `${item.name} 냠냠! ${effectText(item)}`));
    } catch (e) {
      showToast(e instanceof Error ? e.message : '실패했어요.');
    } finally {
      setBusyItem(null);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    await onRefresh();
    setRefreshing(false);
  };

  if (!pet) {
    return (
      <View style={[styles.container, styles.center]}>
        <Text style={styles.empty}>아직 부화한 펫이 없어요.</Text>
      </View>
    );
  }

  const isEgg = pet.stage === 'egg';
  const next = nextStage(pet.level);
  const items = [...game.inventory].sort((a, b) => ITEM_ORDER.indexOf(a.item_id) - ITEM_ORDER.indexOf(b.item_id));

  return (
    <View style={styles.container}>
      <StatusBar style="dark" />
      <ScrollView
        contentContainerStyle={styles.body}
        scrollEnabled={!touchingPet}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={handleRefresh} />}
      >
        <View style={styles.hero}>
          <Text style={styles.level}>
            Lv.{pet.level} · {stageLabel(pet.stage)}
          </Text>
          <PetPlayground
            spriteRef={sprite}
            species={pet.species}
            stage={pet.stage}
            size={200}
            hungry={pet.satiety < 30}
            name={isEgg ? '알' : pet.name}
            onTouchingChange={setTouchingPet}
          />
          <Text style={styles.touchHint}>톡 치거나 쓰다듬고, 꾹 눌러 안아 주세요</Text>
          <Text style={styles.name}>{isEgg ? '???' : pet.name}</Text>
          <Text style={styles.trait}>{isEgg ? '어떤 친구가 태어날까요? 간식을 먹이면 알이 자라요.' : pet.trait}</Text>
          {next && <Text style={styles.nextStage}>Lv.{next.minLevel}에 {next.label} 단계가 돼요</Text>}
        </View>

        <View style={styles.card}>
          <StatBar label="경험치" value={pet.exp} max={pet.exp_to_next} color="#FF6B2C" />
          <StatBar label="친밀도" value={pet.affinity} max={100} color="#F06292" />
          <StatBar label="포만감" value={pet.satiety} max={100} color={pet.satiety < 30 ? '#E57373' : '#81C784'} />
          {pet.satiety < 30 && <Text style={styles.hungry}>배가 고파요… 밥을 주세요!</Text>}
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>가방</Text>
          {items.length === 0 ? (
            <Text style={styles.emptyBag}>
              비어 있어요. 지도에서 간식을 줍거나{'\n'}오늘의 코칭을 완료하면 밥을 받아요.
            </Text>
          ) : (
            items.map((item) => (
              <TouchableOpacity
                key={item.item_id}
                style={styles.itemRow}
                onPress={() => feed(item)}
                disabled={busyItem !== null}
                activeOpacity={0.8}
              >
                <Text style={styles.itemIcon}>{itemIcon(item.item_id)}</Text>
                <View style={{ flex: 1 }}>
                  <Text style={styles.itemName}>
                    {item.name} <Text style={styles.itemQty}>×{item.qty}</Text>
                  </Text>
                  <Text style={styles.itemEffect}>{effectText(item)}</Text>
                </View>
                <Text style={styles.itemAction}>{busyItem === item.item_id ? '…' : '주기'}</Text>
              </TouchableOpacity>
            ))
          )}
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>오늘의 보상</Text>
          <Text style={styles.reward}>
            {game.rewards_today.includes('coaching') ? '✅' : '⬜️'} 코칭 완료 → 기본 밥 2개
          </Text>
          <Text style={styles.reward}>
            {game.rewards_today.includes('diet') ? '✅' : '⬜️'} 식습관 미션 성공 → 건강 샐러드
          </Text>
        </View>

        <PetCollection userId={userId} game={game} onGameChange={onGameChange} onMessage={showToast} />
      </ScrollView>

      {toast !== '' && (
        <View style={styles.toast} pointerEvents="none">
          <Text style={styles.toastText}>{toast}</Text>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFF9F4' },
  center: { alignItems: 'center', justifyContent: 'center' },
  empty: { fontSize: 15, color: '#888888' },
  body: { paddingTop: 64, paddingHorizontal: 20, paddingBottom: 32, gap: 16 },
  hero: { alignItems: 'center', gap: 6 },
  level: {
    fontSize: 13,
    fontWeight: '800',
    color: '#FFFFFF',
    backgroundColor: '#FF6B2C',
    paddingHorizontal: 12,
    paddingVertical: 4,
    borderRadius: 12,
    overflow: 'hidden',
  },
  name: { fontSize: 24, fontWeight: '800', color: '#111111' },
  trait: { fontSize: 13, color: '#888888', textAlign: 'center' },
  touchHint: { fontSize: 11, color: '#B8A9A0', marginTop: -4 },
  nextStage: { fontSize: 12, color: '#FF6B2C', fontWeight: '600' },
  card: { backgroundColor: '#FFFFFF', borderRadius: 20, padding: 18, gap: 14 },
  cardTitle: { fontSize: 16, fontWeight: '700', color: '#111111' },
  stat: { gap: 6 },
  statHeader: { flexDirection: 'row', justifyContent: 'space-between' },
  statLabel: { fontSize: 13, fontWeight: '600', color: '#555555' },
  statValue: { fontSize: 13, color: '#888888' },
  barTrack: { height: 10, borderRadius: 5, backgroundColor: '#F2EDE8', overflow: 'hidden' },
  barFill: { height: '100%', borderRadius: 5 },
  hungry: { fontSize: 13, color: '#E57373', fontWeight: '600' },
  emptyBag: { fontSize: 13, color: '#999999', lineHeight: 20 },
  itemRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  itemIcon: { fontSize: 30 },
  itemName: { fontSize: 15, fontWeight: '600', color: '#111111' },
  itemQty: { fontSize: 13, color: '#FF6B2C' },
  itemEffect: { fontSize: 12, color: '#999999', marginTop: 2 },
  itemAction: {
    fontSize: 13,
    fontWeight: '700',
    color: '#FF6B2C',
    borderWidth: 1.5,
    borderColor: '#FF6B2C',
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 6,
    overflow: 'hidden',
  },
  reward: { fontSize: 14, color: '#444444' },
  toast: {
    position: 'absolute',
    bottom: 24,
    alignSelf: 'center',
    backgroundColor: 'rgba(17,17,17,0.85)',
    paddingHorizontal: 18,
    paddingVertical: 12,
    borderRadius: 20,
  },
  toastText: { color: '#FFFFFF', fontSize: 14, fontWeight: '600' },
});

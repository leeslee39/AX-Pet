import { Image, StyleSheet, Text, View } from 'react-native';
import { SvgXml } from 'react-native-svg';

import { EGG_ART, PET_ART } from '../game/petArt';
import { EGG_IMAGE, PET_IMAGES } from '../game/petImages';
import { getSpecies } from '../game/pets';
import type { PetStage } from '../game/stages';

type Props = {
  species: string | null;
  stage: PetStage; // 'egg' 이면 종과 무관하게 공용 알
  size?: number;
};

// 단계별 그림: PNG(고품질) → SVG → 대표색 원 + 이모지(알은 점무늬 타원) 순으로 있는 것을 쓴다.
export default function PetAvatar({ species, stage, size = 160 }: Props) {
  if (stage === 'egg' || !species) {
    if (EGG_IMAGE) return <Image source={EGG_IMAGE} style={{ width: size, height: size }} resizeMode="contain" />;
    if (EGG_ART) return <SvgXml xml={EGG_ART} width={size} height={size} />;
    return (
      <View style={[styles.egg, { width: size * 0.7, height: size * 0.9, borderRadius: size * 0.35 }]}>
        <View style={[styles.eggSpot, { top: '25%', left: '20%' }]} />
        <View style={[styles.eggSpot, { top: '55%', right: '18%' }]} />
        <View style={[styles.eggSpot, { bottom: '15%', left: '35%' }]} />
      </View>
    );
  }

  const png = PET_IMAGES[species]?.[stage];
  if (png) return <Image source={png} style={{ width: size, height: size }} resizeMode="contain" />;

  const art = PET_ART[species];
  // 아트 일부 단계가 아직 없으면 가까운 단계로 대신한다.
  const xml = art ? art[stage] || art.baby : null;
  if (xml) return <SvgXml xml={xml} width={size} height={size} />;

  const info = getSpecies(species);
  return (
    <View
      style={[
        styles.placeholder,
        { width: size, height: size, borderRadius: size / 2, backgroundColor: info?.color ?? '#EEE' },
      ]}
    >
      <Text style={{ fontSize: size * 0.5 }}>{info?.emoji ?? '❔'}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  placeholder: { alignItems: 'center', justifyContent: 'center', borderWidth: 4, borderColor: '#FFFFFF' },
  egg: { backgroundColor: '#FFF4E0', borderWidth: 4, borderColor: '#F3D9B5', overflow: 'hidden' },
  eggSpot: { position: 'absolute', width: 18, height: 18, borderRadius: 9, backgroundColor: '#FF6B2C', opacity: 0.8 },
});

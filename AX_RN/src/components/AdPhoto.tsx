import { useState } from 'react';
import { Image, StyleSheet, Text, View, type StyleProp, type ViewStyle } from 'react-native';

import { API_BASE_URL } from '../api/config';
import { itemIcon } from '../game/items';

type Props = { url: string | null; name: string; itemId: string; style: StyleProp<ViewStyle>; small?: boolean };

// 광고 장소 사진. 아직 사진이 없거나 못 불러오면 장소 이름을 간판처럼 보여준다.
export default function AdPhoto({ url, name, itemId, style, small = false }: Props) {
  const [failed, setFailed] = useState<string | null>(null);
  if (url && failed !== url) {
    const uri = url.startsWith('/') ? `${API_BASE_URL}${url}` : url;
    return (
      <View style={[styles.box, style]}>
        <Image source={{ uri }} style={StyleSheet.absoluteFill} resizeMode="cover" onError={() => setFailed(url)} accessibilityLabel={name} />
      </View>
    );
  }
  return (
    <View style={[styles.box, styles.sign, style]}>
      <Text style={{ fontSize: small ? 20 : 34 }}>{itemIcon(itemId)}</Text>
      {!small && <Text style={styles.signText} numberOfLines={2}>{name}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { overflow: 'hidden', backgroundColor: '#EFEAFB' },
  sign: { alignItems: 'center', justifyContent: 'center', gap: 4, padding: 4 },
  signText: { fontSize: 18, fontWeight: '800', color: '#5B3FB8', textAlign: 'center' },
});

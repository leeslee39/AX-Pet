import { useEffect, useRef } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';

export const ITEM_HEIGHT = 52;
export const PICKER_HEIGHT = ITEM_HEIGHT * 3;

const LOOP_REPEAT = 50;

type Item = { label: string; value: number };

type Props = {
  items: Item[];
  selectedValue: number;
  onChange: (value: number) => void;
  loop?: boolean;
};

export default function WheelPicker({ items, selectedValue, onChange, loop = false }: Props) {
  const scrollRef = useRef<ScrollView>(null);
  const middleStart = loop ? Math.floor(LOOP_REPEAT / 2) * items.length : 0;

  const displayItems = loop
    ? Array.from({ length: LOOP_REPEAT }, () => items).flat()
    : items;

  useEffect(() => {
    const idx = items.findIndex((item) => item.value === selectedValue);
    if (idx >= 0) {
      scrollRef.current?.scrollTo({ y: (idx + middleStart) * ITEM_HEIGHT, animated: false });
    }
  }, [selectedValue, items.length]);

  const handleScrollEnd = (e: any) => {
    const rawIndex = Math.round(e.nativeEvent.contentOffset.y / ITEM_HEIGHT);
    const clamped = Math.max(0, Math.min(rawIndex, displayItems.length - 1));
    onChange(displayItems[clamped].value);
  };

  return (
    <View style={styles.wrapper}>
      <ScrollView
        ref={scrollRef}
        showsVerticalScrollIndicator={false}
        snapToInterval={ITEM_HEIGHT}
        decelerationRate="fast"
        onMomentumScrollEnd={handleScrollEnd}
        nestedScrollEnabled
        contentContainerStyle={{ paddingVertical: ITEM_HEIGHT }}
      >
        {displayItems.map((item, index) => {
          const isSelected = item.value === selectedValue;
          return (
            <View key={index} style={styles.item}>
              <Text style={[styles.itemText, isSelected && styles.itemTextSelected]}>
                {item.label}
              </Text>
            </View>
          );
        })}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  wrapper: {
    width: '100%',
    height: PICKER_HEIGHT,
    overflow: 'hidden',
  },
  item: {
    height: ITEM_HEIGHT,
    alignItems: 'center',
    justifyContent: 'center',
  },
  itemText: {
    fontSize: 20,
    color: '#CCCCCC',
  },
  itemTextSelected: {
    color: '#FF6B2C',
  },
});

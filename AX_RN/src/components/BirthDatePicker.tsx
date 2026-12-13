import { useEffect } from 'react';
import { StyleSheet, View } from 'react-native';

import WheelPicker, { PICKER_HEIGHT } from './WheelPicker';

const currentYear = new Date().getFullYear();

const YEARS = Array.from({ length: currentYear - 1939 }, (_, i) => ({
  label: String(currentYear - i),
  value: currentYear - i,
}));

const MONTHS = Array.from({ length: 12 }, (_, i) => ({
  label: String(i + 1).padStart(2, '0'),
  value: i + 1,
}));

const daysInMonth = (year: number, month: number) =>
  new Date(year, month, 0).getDate();

type Props = {
  year: number;
  month: number;
  day: number;
  onYearChange: (year: number) => void;
  onMonthChange: (month: number) => void;
  onDayChange: (day: number) => void;
};

export default function BirthDatePicker({
  year, month, day, onYearChange, onMonthChange, onDayChange,
}: Props) {
  const maxDay = daysInMonth(year, month);

  const days = Array.from({ length: maxDay }, (_, i) => ({
    label: String(i + 1).padStart(2, '0'),
    value: i + 1,
  }));

  // 월/연도 변경 시 일 수 초과하면 자동 조정
  useEffect(() => {
    if (day > maxDay) {
      onDayChange(maxDay);
    }
  }, [maxDay]);

  return (
    <View style={[styles.container, { height: PICKER_HEIGHT }]}>
      <View style={styles.column}>
        <WheelPicker items={YEARS} selectedValue={year} onChange={onYearChange} />
      </View>

      <View style={styles.divider} />

      <View style={styles.column}>
        <WheelPicker items={MONTHS} selectedValue={month} onChange={onMonthChange} loop />
      </View>

      <View style={styles.divider} />

      <View style={styles.column}>
        <WheelPicker items={days} selectedValue={Math.min(day, maxDay)} onChange={onDayChange} loop />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    backgroundColor: '#F8F8F8',
    borderRadius: 16,
    overflow: 'hidden',
  },
  column: {
    flex: 1,
    alignItems: 'center',
  },
  divider: {
    width: 1,
    backgroundColor: '#EEEEEE',
    marginVertical: 12,
  },
});

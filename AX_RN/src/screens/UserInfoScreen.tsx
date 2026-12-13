import { StatusBar } from 'expo-status-bar';
import { useState } from 'react';
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

import { createUser, type UserProfile } from '../api/userApi';
import BirthDatePicker from '../components/BirthDatePicker';

const GENDER_OPTIONS = ['남성', '여성'];

type Props = {
  onComplete: (profile: UserProfile) => void;
};

export default function UserInfoScreen({ onComplete }: Props) {
  const [name, setName] = useState('');
  const [birthYear, setBirthYear] = useState(2000);
  const [birthMonth, setBirthMonth] = useState(1);
  const [birthDay, setBirthDay] = useState(1);
  const [gender, setGender] = useState<string | null>(null);
  const [job, setJob] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isValid = name.trim().length > 0;

  const birthDate = `${birthYear}-${String(birthMonth).padStart(2, '0')}-${String(birthDay).padStart(2, '0')}`;

  const handleSubmit = async () => {
    if (!isValid || loading) return;
    setLoading(true);
    setError(null);
    try {
      const profile = await createUser({ name: name.trim(), birthDate, gender, job: job.trim() || null });
      onComplete(profile);
    } catch (e) {
      setError(e instanceof Error ? e.message : '오류가 발생했습니다.');
      setLoading(false);
    }
  };

  return (
    <View style={styles.root}>
      <StatusBar style="dark" />

      {/* 헤더 */}
      <View style={styles.header}>
        <Text style={styles.title}>기본 정보 입력</Text>
        <Text style={styles.subtitle}>맞춤형 건강 분석을 위해 간단한 정보를 알려주세요</Text>
      </View>

      {/* 폼 - 포커스된 입력창만 키보드 위로 올라옴 */}
      <ScrollView
        style={styles.formScroll}
        contentContainerStyle={styles.form}
        keyboardShouldPersistTaps="handled"
        automaticallyAdjustKeyboardInsets
        showsVerticalScrollIndicator={false}
      >
        {/* 이름 */}
        <View style={styles.field}>
          <Text style={styles.label}>이름 <Text style={styles.required}>*</Text></Text>
          <TextInput
            style={styles.input}
            value={name}
            onChangeText={setName}
            placeholder="홍길동"
            placeholderTextColor="#CCCCCC"
            returnKeyType="done"
          />
        </View>

        {/* 생년월일 */}
        <View style={styles.field}>
          <Text style={styles.label}>생년월일</Text>
          <BirthDatePicker
            year={birthYear}
            month={birthMonth}
            day={birthDay}
            onYearChange={setBirthYear}
            onMonthChange={setBirthMonth}
            onDayChange={setBirthDay}
          />
        </View>

        {/* 성별 */}
        <View style={styles.field}>
          <Text style={styles.label}>성별</Text>
          <View style={styles.genderRow}>
            {GENDER_OPTIONS.map((option) => (
              <TouchableOpacity
                key={option}
                style={[styles.genderButton, gender === option && styles.genderButtonActive]}
                onPress={() => setGender(gender === option ? null : option)}
                activeOpacity={0.75}
              >
                <Text style={[styles.genderText, gender === option && styles.genderTextActive]}>
                  {option}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
        </View>

        {/* 직업 */}
        <View style={styles.field}>
          <Text style={styles.label}>직업</Text>
          <TextInput
            style={styles.input}
            value={job}
            onChangeText={setJob}
            placeholder="예) 직장인, 학생, 자영업자"
            placeholderTextColor="#CCCCCC"
            returnKeyType="done"
            onSubmitEditing={handleSubmit}
          />
        </View>

        {error && <Text style={styles.errorText}>{error}</Text>}
      </ScrollView>

      {/* 버튼 - 하단 고정 */}
      <View style={styles.footer}>
        <TouchableOpacity
          style={[styles.submitButton, (!isValid || loading) && styles.submitButtonDisabled]}
          onPress={handleSubmit}
          activeOpacity={0.85}
          disabled={!isValid || loading}
        >
          {loading ? (
            <ActivityIndicator color="#FFFFFF" />
          ) : (
            <Text style={styles.submitText}>시작하기</Text>
          )}
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: '#FFFFFF',
  },
  header: {
    paddingHorizontal: 28,
    paddingTop: 72,
    paddingBottom: 24,
  },
  title: {
    fontSize: 26,
    fontWeight: '700',
    color: '#111111',
    marginBottom: 8,
  },
  subtitle: {
    fontSize: 14,
    color: '#AAAAAA',
    lineHeight: 20,
  },
  formScroll: {
    flex: 1,
  },
  form: {
    paddingHorizontal: 24,
    gap: 20,
    paddingBottom: 16,
  },
  field: {
    gap: 8,
  },
  label: {
    fontSize: 13,
    fontWeight: '600',
    color: '#666666',
    marginLeft: 4,
  },
  required: {
    color: '#FF6B2C',
  },
  input: {
    backgroundColor: '#F6F6F6',
    borderRadius: 14,
    paddingHorizontal: 18,
    paddingVertical: 15,
    fontSize: 16,
    color: '#111111',
  },
  genderRow: {
    flexDirection: 'row',
    gap: 10,
  },
  genderButton: {
    flex: 1,
    paddingVertical: 13,
    borderRadius: 14,
    backgroundColor: '#F6F6F6',
    alignItems: 'center',
    borderWidth: 1.5,
    borderColor: 'transparent',
  },
  genderButtonActive: {
    backgroundColor: '#FFF3EE',
    borderColor: '#FF6B2C',
  },
  genderText: {
    fontSize: 15,
    color: '#999999',
    fontWeight: '500',
  },
  genderTextActive: {
    color: '#FF6B2C',
    fontWeight: '700',
  },
  errorText: {
    color: '#FF3B30',
    fontSize: 13,
    textAlign: 'center',
    marginTop: 4,
  },
  footer: {
    paddingHorizontal: 24,
    paddingBottom: 48,
    paddingTop: 16,
  },
  submitButton: {
    backgroundColor: '#FF6B2C',
    borderRadius: 16,
    paddingVertical: 18,
    alignItems: 'center',
  },
  submitButtonDisabled: {
    opacity: 0.4,
  },
  submitText: {
    fontSize: 17,
    fontWeight: '700',
    color: '#FFFFFF',
  },
});

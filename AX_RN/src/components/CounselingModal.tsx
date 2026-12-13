import { useEffect, useRef, useState } from 'react';
import {
  Animated,
  Dimensions,
  Easing,
  FlatList,
  Keyboard,
  Modal,
  Platform,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

import { streamChat, type HistoryItem, type InjuryChoiceGroup } from '../api/chatApi';
import { syncPghdToServer, syncCurrentLocationToServer } from '../api/pghdApi';
import { getTodayActivity } from '../health/getTodayActivity';

const { height } = Dimensions.get('window');
const CHAR_INTERVAL_MS = 15;
const androidBottomInset = Platform.OS === 'android' ? 56 : 0;
const androidKeyboardLift = Platform.OS === 'android' ? 45 : 0;

type Message = {
  id: string;
  role: 'agent' | 'user';
  text: string;
  streaming?: boolean;
};

type Props = {
  visible: boolean;
  userId: string;
  onClose: () => void;
  mode?: 'auto' | 'manual';
  onCoachingUpdated?: () => void;
};

export default function CounselingModal({ visible, userId, onClose, mode = 'auto', onCoachingUpdated }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [choices, setChoices] = useState<string[]>([]);
  const [injuryChoices, setInjuryChoices] = useState<InjuryChoiceGroup[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [statusLabel, setStatusLabel] = useState('');
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [kbHeight, setKbHeight] = useState(0);
  const listRef = useRef<FlatList>(null);
  const agentIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const slideAnim = useRef(new Animated.Value(height)).current;
  const started = useRef(false);
  const sessionIdRef = useRef<string>('');

  // 세션 식별자 — 모달이 열릴 때 1회 생성, 닫을 때까지 유지 (서버 thread 격리/영속)
  const newSessionId = () =>
    `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

  const scrollToEnd = () =>
    setTimeout(() => listRef.current?.scrollToEnd({ animated: true }), 50);

  useEffect(() => {
    const showEvent = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hideEvent = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const show = Keyboard.addListener(showEvent, (e) => setKbHeight(e.endCoordinates.height));
    const hide = Keyboard.addListener(hideEvent, () => setKbHeight(0));
    return () => { show.remove(); hide.remove(); };
  }, []);

  useEffect(() => {
    if (visible) {
      Animated.timing(slideAnim, {
        toValue: 0,
        duration: 380,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: true,
      }).start();
      if (!started.current) {
        started.current = true;
        sessionIdRef.current = newSessionId();
        if (mode === 'auto') {
          triggerAgent('시작', false);
        }
      }
    } else {
      Animated.timing(slideAnim, {
        toValue: height,
        duration: 300,
        easing: Easing.in(Easing.cubic),
        useNativeDriver: true,
      }).start();
    }
  }, [visible]);

  const handleClose = () => {
    started.current = false;
    sessionIdRef.current = '';
    setMessages([]);
    setChoices([]);
    setHistory([]);
    setInput('');
    setLoading(false);
    setStatusLabel('');
    onClose();
  };

  const triggerAgent = (userText: string, showUserBubble: boolean) => {
    if (loading) return;

    const agentId = `agent_${Date.now()}`;
    const agentMsg: Message = { id: agentId, role: 'agent', text: '', streaming: true };
    let buffered = '';

    setMessages((prev) =>
      showUserBubble
        ? [...prev, { id: `user_${Date.now()}`, role: 'user', text: userText }, agentMsg]
        : [...prev, agentMsg],
    );
    setChoices([]);
    setInjuryChoices([]);
    setInput('');
    setLoading(true);
    setStatusLabel('');
    scrollToEnd();

    streamChat(
      { userId, sessionType: 'counseling', message: userText, history, sessionId: sessionIdRef.current },
      {
        onToken: (token) => { buffered += token; },
        onChoices: (options) => setChoices(options),
        onInjuryChoices: (injuries) => setInjuryChoices(injuries),
        onPersonaStart: () => {},
        onCoachingUpdated,
        onStatus: (label) => setStatusLabel(label),
        onPghdRequest: () => {
          getTodayActivity(userId)
            .then((activity) => syncPghdToServer(userId, activity))
            .catch(() => {});
        },
        onGpsRequest: () => {
          syncCurrentLocationToServer(userId).catch(() => {});
        },
        onDone: (newHistory) => {
          setHistory(newHistory);
          setLoading(false);
          setStatusLabel('');

          let i = 0;
          if (agentIntervalRef.current) clearInterval(agentIntervalRef.current);
          agentIntervalRef.current = setInterval(() => {
            i += 1;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === agentId
                  ? { ...m, text: buffered.slice(0, i), streaming: i < buffered.length }
                  : m,
              ),
            );
            scrollToEnd();
            if (i >= buffered.length) {
              clearInterval(agentIntervalRef.current!);
              agentIntervalRef.current = null;
            }
          }, CHAR_INTERVAL_MS);
        },
        onError: (error) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === agentId
                ? { ...m, text: `오류: ${error.message}`, streaming: false }
                : m,
            ),
          );
          setLoading(false);
          setStatusLabel('');
        },
      },
    );
  };

  const sendMessage = (text: string) => {
    if (!text.trim() || loading) return;
    triggerAgent(text.trim(), true);
  };

  const bottomInset = kbHeight > 0 ? 0 : androidBottomInset;
  const keyboardLift = kbHeight > 0 ? androidKeyboardLift : 0;
  const sheetHeight = kbHeight > 0 ? height - kbHeight : height * 0.82;

  return (
    <Modal visible={visible} transparent animationType="none" onRequestClose={handleClose}>
      <View style={styles.overlay}>
        <TouchableOpacity style={styles.backdrop} activeOpacity={1} onPress={handleClose} />

        <Animated.View style={[styles.sheet, {
          transform: [{ translateY: slideAnim }],
          height: sheetHeight,
          marginBottom: kbHeight + keyboardLift,
        }]}>
          {/* 헤더 */}
          <View style={styles.header}>
            <View style={styles.handle} />
            <View style={styles.headerRow}>
              <View style={styles.headerLeft}>
                <View style={styles.headerDot} />
                <Text style={styles.headerTitle}>{mode === 'manual' ? '운동 파트너' : '상담 에이전트'}</Text>
              </View>
              <TouchableOpacity onPress={handleClose} hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}>
                <Text style={styles.closeBtn}>✕</Text>
              </TouchableOpacity>
            </View>
          </View>

          {/* 메시지 목록 */}
          <FlatList
            ref={listRef}
            data={messages}
            keyExtractor={(item) => item.id}
            style={{ flex: 1 }}
            contentContainerStyle={styles.messageList}
            onContentSizeChange={scrollToEnd}
            renderItem={({ item }) => (
              <View style={[styles.bubble, item.role === 'user' ? styles.bubbleUser : styles.bubbleAgent]}>
                <Text style={[styles.bubbleText, item.role === 'user' ? styles.bubbleTextUser : styles.bubbleTextAgent]}>
                  {item.text}
                  {item.streaming && <Text style={styles.cursor}>▍</Text>}
                </Text>
              </View>
            )}
          />

          {/* 에이전트 작업 상태 */}
          {loading && statusLabel !== '' && (
            <View style={styles.statusRow}>
              <Text style={styles.statusDot}>●</Text>
              <Text style={styles.statusText}>{statusLabel}...</Text>
            </View>
          )}

          {/* 부상별 선택지 */}
          {injuryChoices.length > 0 && (
            <View style={styles.choiceList}>
              {injuryChoices.map((group) => (
                <View key={group.label}>
                  <Text style={styles.injuryGroupLabel}>{group.label} 상태</Text>
                  <View style={styles.injuryGroupRow}>
                    {group.options.map((opt) => (
                      <TouchableOpacity
                        key={opt}
                        style={styles.choiceBtn}
                        onPress={() => sendMessage(`${group.label}: ${opt}`)}
                        activeOpacity={0.75}
                      >
                        <Text style={styles.choiceText}>{opt}</Text>
                      </TouchableOpacity>
                    ))}
                  </View>
                </View>
              ))}
            </View>
          )}

          {/* 선택지 */}
          {choices.length > 0 && (
            <View style={styles.choiceList}>
              {choices.map((opt) => (
                <TouchableOpacity
                  key={opt}
                  style={styles.choiceBtn}
                  onPress={() => sendMessage(opt)}
                  activeOpacity={0.75}
                >
                  <Text style={styles.choiceText}>{opt}</Text>
                </TouchableOpacity>
              ))}
            </View>
          )}

          {/* 입력창 */}
          <View
            style={[
              styles.inputRow,
              { paddingBottom: (kbHeight > 0 ? 12 : 28) + bottomInset },
            ]}
          >
            <TextInput
              style={styles.input}
              value={input}
              onChangeText={setInput}
              placeholder="메시지를 입력하세요"
              placeholderTextColor="#BBBBBB"
              multiline
              editable={!loading}
            />
            <TouchableOpacity
              style={[styles.sendBtn, (!input.trim() || loading) && styles.sendBtnDisabled]}
              onPress={() => sendMessage(input)}
              disabled={!input.trim() || loading}
              activeOpacity={0.8}
            >
              <Text style={styles.sendIcon}>↑</Text>
            </TouchableOpacity>
          </View>
        </Animated.View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: { flex: 1, justifyContent: 'flex-end' },
  backdrop: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(0,0,0,0.35)' },
  sheet: {
    backgroundColor: '#FFFFFF',
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    overflow: 'hidden',
  },
  handle: {
    width: 36,
    height: 4,
    borderRadius: 2,
    backgroundColor: '#E0E0E0',
    alignSelf: 'center',
    marginTop: 10,
    marginBottom: 4,
  },
  header: {
    borderBottomWidth: 1,
    borderBottomColor: '#F0F0F0',
    paddingBottom: 12,
    paddingHorizontal: 20,
  },
  headerRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  headerLeft: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  headerDot: { width: 9, height: 9, borderRadius: 5, backgroundColor: '#FF6B2C' },
  headerTitle: { fontSize: 16, fontWeight: '700', color: '#111111' },
  closeBtn: { fontSize: 16, color: '#999999' },
  messageList: { padding: 16, paddingBottom: 12, gap: 10, flexGrow: 1 },
  bubble: { maxWidth: '80%', borderRadius: 18, paddingHorizontal: 14, paddingVertical: 10 },
  bubbleAgent: { alignSelf: 'flex-start', backgroundColor: '#F4F4F4', borderBottomLeftRadius: 4 },
  bubbleUser: { alignSelf: 'flex-end', backgroundColor: '#FF6B2C', borderBottomRightRadius: 4 },
  bubbleText: { fontSize: 14, lineHeight: 21 },
  bubbleTextAgent: { color: '#111111' },
  bubbleTextUser: { color: '#FFFFFF' },
  cursor: { color: '#FF6B2C' },
  statusRow: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 18, paddingBottom: 8 },
  statusDot: { fontSize: 8, color: '#FF6B2C' },
  statusText: { fontSize: 13, color: '#999999', fontStyle: 'italic' },
  choiceList: { paddingHorizontal: 14, paddingBottom: 8, gap: 6 },
  injuryGroupLabel: { fontSize: 11, color: '#999999', fontWeight: '600', marginBottom: 4, marginTop: 4, paddingHorizontal: 2 },
  injuryGroupRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  choiceBtn: {
    backgroundColor: '#FFF3EE',
    borderWidth: 1,
    borderColor: '#FF6B2C',
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 9,
  },
  choiceText: { fontSize: 13, color: '#FF6B2C', fontWeight: '500' },
  inputRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: 14,
    paddingVertical: 10,
    paddingBottom: 28,
    borderTopWidth: 1,
    borderTopColor: '#F0F0F0',
    backgroundColor: '#FFFFFF',
  },
  input: {
    flex: 1,
    backgroundColor: '#F4F4F4',
    borderRadius: 20,
    paddingHorizontal: 16,
    paddingVertical: 10,
    fontSize: 14,
    color: '#111111',
    maxHeight: 100,
  },
  sendBtn: { width: 40, height: 40, borderRadius: 20, backgroundColor: '#FF6B2C', alignItems: 'center', justifyContent: 'center' },
  sendBtnDisabled: { backgroundColor: '#E0E0E0' },
  sendIcon: { fontSize: 16, color: '#FFFFFF', fontWeight: '700' },
});

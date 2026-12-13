import { StatusBar } from 'expo-status-bar';
import { useEffect, useRef, useState } from 'react';
import {
  FlatList,
  KeyboardAvoidingView,
  Platform,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

import { streamChat, type HistoryItem, type SessionType } from '../api/chatApi';
import { syncCurrentLocationToServer } from '../api/pghdApi';
import { type UserProfile } from '../api/userApi';

const SESSION_TYPE: SessionType = 'onboarding';
const CHAR_INTERVAL_MS = 15;

const WELCOME_MESSAGE =
  '안녕하세요! 저는 헬스케어 AX 에이전트입니다.\n\n사용자님의 건강 환경에 맞는 맞춤형 케어를 위해 간단한 질문 드릴게요!';

type Message = {
  id: string;
  role: 'agent' | 'user';
  text: string;
  streaming?: boolean;
};

type Props = {
  profile: UserProfile | null;
  active: boolean;
  // 페르소나 분석은 별도 페이지(PersonaScreen)에서 표시한다.
  onPersonaStart: () => void;
  onPersonaDone: (text: string) => void;
};

// ── 메인 화면 ──────────────────────────────────────────────────────────────────

export default function AgentScreen({ profile, active, onPersonaStart, onPersonaDone }: Props) {
  const [messages, setMessages] = useState<Message[]>([
    { id: 'welcome', role: 'agent', text: '', streaming: true },
  ]);
  const [choices, setChoices] = useState<string[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const listRef = useRef<FlatList>(null);
  const welcomeIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const agentIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const scrollToEnd = () =>
    setTimeout(() => listRef.current?.scrollToEnd({ animated: true }), 50);

  // 화면 진입 시 환영 메시지 타이핑 후 첫 질문 요청
  useEffect(() => {
    if (!active) return;
    let i = 0;
    welcomeIntervalRef.current = setInterval(() => {
      i += 1;
      setMessages((prev) =>
        prev.map((m) =>
          m.id === 'welcome'
            ? { ...m, text: WELCOME_MESSAGE.slice(0, i), streaming: i < WELCOME_MESSAGE.length }
            : m,
        ),
      );
      scrollToEnd();

      if (i >= WELCOME_MESSAGE.length) {
        clearInterval(welcomeIntervalRef.current!);
        welcomeIntervalRef.current = null;
        const initialMsg = profile?.job
          ? `시작. 저는 ${profile.name}이고 ${profile.job} 종사자입니다.`
          : '시작';
        setTimeout(() => triggerAgent(initialMsg, false), 400);
      }
    }, CHAR_INTERVAL_MS);

    return () => {
      if (welcomeIntervalRef.current) clearInterval(welcomeIntervalRef.current);
    };
  }, [active]);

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
    setInput('');
    setLoading(true);
    scrollToEnd();

    streamChat(
      { userId: profile?.userId ?? 'ax_user_001', sessionType: SESSION_TYPE, message: userText, history },
      {
        onToken: (token) => {
          buffered += token;
        },
        onChoices: (options) => setChoices(options),
        onPersonaStart: () => {
          // 페르소나는 채팅이 아닌 별도 페이지에서 분석/표시한다.
          buffered = '';
          setMessages((prev) => prev.filter((m) => m.id !== agentId));
          onPersonaStart();
          scrollToEnd();
        },
        onDone: (newHistory, personaUpdated) => {
          setHistory(newHistory);
          setLoading(false);

          if (personaUpdated) {
            setMessages((prev) => prev.filter((m) => m.id !== agentId));
            onPersonaDone(buffered);
            return;
          }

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
        onGpsRequest: () => {
          syncCurrentLocationToServer(profile?.userId ?? 'ax_user_001').catch(() => {});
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
        },
      },
    );
  };

  const sendMessage = (text: string) => {
    if (!text.trim() || loading) return;
    triggerAgent(text.trim(), true);
  };

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      keyboardVerticalOffset={0}
    >
      <StatusBar style="dark" />

      <View style={styles.header}>
        <View style={styles.headerDot} />
        <Text style={styles.headerTitle}>대상자 분석 에이전트</Text>
      </View>

      <FlatList
        ref={listRef}
        data={messages}
        keyExtractor={(item) => item.id}
        contentContainerStyle={styles.messageList}
        keyboardShouldPersistTaps="handled"
        onContentSizeChange={scrollToEnd}
        renderItem={({ item }) => {
          return (
            <View
              style={[
                styles.bubble,
                item.role === 'user' ? styles.bubbleUser : styles.bubbleAgent,
              ]}
            >
              <Text
                style={[
                  styles.bubbleText,
                  item.role === 'user' ? styles.bubbleTextUser : styles.bubbleTextAgent,
                ]}
              >
                {item.text}
                {item.streaming && <Text style={styles.cursor}>▍</Text>}
              </Text>
            </View>
          );
        }}
      />

      {choices.length > 0 && (
        <View style={styles.choiceList}>
          {choices.map((option) => (
            <TouchableOpacity
              key={option}
              style={styles.choiceButton}
              onPress={() => sendMessage(option)}
              activeOpacity={0.75}
            >
              <Text style={styles.choiceText}>{option}</Text>
            </TouchableOpacity>
          ))}
        </View>
      )}

      <View style={styles.inputRow}>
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
          style={[
            styles.sendButton,
            (!input.trim() || loading) && styles.sendButtonDisabled,
          ]}
          onPress={() => sendMessage(input)}
          activeOpacity={0.8}
          disabled={!input.trim() || loading}
        >
          <Text style={styles.sendIcon}>↑</Text>
        </TouchableOpacity>
      </View>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#FFFFFF' },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingTop: 64,
    paddingBottom: 16,
    paddingHorizontal: 24,
    borderBottomWidth: 1,
    borderBottomColor: '#F0F0F0',
  },
  headerDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: '#FF6B2C' },
  headerTitle: { fontSize: 17, fontWeight: '700', color: '#111111' },
  messageList: { padding: 20, paddingBottom: 40, gap: 12, flexGrow: 1 },
  bubble: { maxWidth: '80%', borderRadius: 18, paddingHorizontal: 16, paddingVertical: 12 },
  bubbleAgent: { alignSelf: 'flex-start', backgroundColor: '#F4F4F4', borderBottomLeftRadius: 4 },
  bubbleUser: { alignSelf: 'flex-end', backgroundColor: '#FF6B2C', borderBottomRightRadius: 4 },
  bubbleText: { fontSize: 15, lineHeight: 22 },
  bubbleTextAgent: { color: '#111111' },
  bubbleTextUser: { color: '#FFFFFF' },
  cursor: { color: '#FF6B2C' },
  choiceList: { paddingHorizontal: 16, paddingVertical: 8, gap: 8 },
  choiceButton: {
    backgroundColor: '#FFF3EE',
    borderWidth: 1,
    borderColor: '#FF6B2C',
    borderRadius: 12,
    paddingHorizontal: 16,
    paddingVertical: 10,
  },
  choiceText: { fontSize: 14, color: '#FF6B2C', fontWeight: '500' },
  inputRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 10,
    paddingHorizontal: 16,
    paddingVertical: 12,
    paddingBottom: 32,
    borderTopWidth: 1,
    borderTopColor: '#F0F0F0',
    backgroundColor: '#FFFFFF',
  },
  input: {
    flex: 1,
    backgroundColor: '#F4F4F4',
    borderRadius: 22,
    paddingHorizontal: 18,
    paddingVertical: 12,
    fontSize: 15,
    color: '#111111',
    maxHeight: 120,
  },
  sendButton: { width: 44, height: 44, borderRadius: 22, backgroundColor: '#FF6B2C', alignItems: 'center', justifyContent: 'center' },
  sendButtonDisabled: { backgroundColor: '#E0E0E0' },
  sendIcon: { fontSize: 18, color: '#FFFFFF', fontWeight: '700' },
});

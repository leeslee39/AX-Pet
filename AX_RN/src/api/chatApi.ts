import { authHeaders, getToken } from './auth';
import { encryptionEnabled, secureStream } from './secure';
import { API_BASE_URL } from './config';

export type SessionType = 'onboarding' | 'daily_coaching' | 'counseling';

export type HistoryItem = {
  role: 'user' | 'assistant';
  content: string;
};

export type InjuryChoiceGroup = {
  label: string;
  options: string[];
};

type StreamCallbacks = {
  onToken: (token: string) => void;
  onChoices: (options: string[]) => void;
  onInjuryChoices?: (injuries: InjuryChoiceGroup[]) => void;
  onPersonaStart: () => void;
  onDone: (history: HistoryItem[], personaUpdated: boolean) => void;
  onError: (error: Error) => void;
  onCoachingUpdated?: () => void;
  onPghdRequest?: () => void;
  onGpsRequest?: () => void;
  onStatus?: (label: string) => void;
};

const processLines = (lines: string[], callbacks: StreamCallbacks) => {
  for (const line of lines) {
    if (!line.startsWith('data: ')) continue;
    try {
      const event = JSON.parse(line.slice(6));
      if (event.type === 'token') callbacks.onToken(event.content);
      else if (event.type === 'choices') callbacks.onChoices(event.options);
      else if (event.type === 'injury_choices') callbacks.onInjuryChoices?.(event.injuries);
      else if (event.type === 'persona_start') callbacks.onPersonaStart();
      else if (event.type === 'done') callbacks.onDone(event.history ?? [], event.persona_updated ?? false);
      else if (event.type === 'coaching_updated') callbacks.onCoachingUpdated?.();
      else if (event.type === 'pghd_request') callbacks.onPghdRequest?.();
      else if (event.type === 'gps_request') callbacks.onGpsRequest?.();
      else if (event.type === 'status') callbacks.onStatus?.(event.label);
    } catch {
      // 파싱 불가한 라인 무시
    }
  }
};

export const streamChat = (
  params: {
    userId: string;
    sessionType: SessionType;
    message: string;
    history: HistoryItem[];
    sessionId?: string;
  },
  callbacks: StreamCallbacks,
): void => {
  const payload = JSON.stringify({
    user_id: params.userId,
    session_type: params.sessionType,
    message: params.message,
    history: params.history,
    session_id: params.sessionId,
  });

  // 암호화 터널: 조각이 오는 대로 풀어서 그대로 SSE 줄 처리에 넘긴다
  if (encryptionEnabled()) {
    let sseBuffer = '';
    void authHeaders().then((auth) =>
      secureStream('/api/chat/', 'POST', { 'Content-Type': 'application/json', ...auth }, payload, {
        onText: (text) => {
          sseBuffer += text;
          const lines = sseBuffer.split('\n');
          sseBuffer = lines.pop() ?? '';
          processLines(lines, callbacks);
        },
        onDone: () => {
          if (sseBuffer) processLines(sseBuffer.split('\n'), callbacks);
        },
        onError: callbacks.onError,
      }, 360000),
    );
    return;
  }

  const xhr = new XMLHttpRequest();
  xhr.open('POST', `${API_BASE_URL}/api/chat/`);
  xhr.setRequestHeader('Content-Type', 'application/json');

  let processedLength = 0;
  let buffer = '';

  xhr.onprogress = () => {
    const chunk = xhr.responseText.slice(processedLength);
    processedLength = xhr.responseText.length;

    buffer += chunk;
    const lines = buffer.split('\n');
    buffer = lines.pop() ?? '';

    processLines(lines, callbacks);
  };

  xhr.onload = () => {
    // 마지막 남은 버퍼 처리
    if (buffer) {
      processLines(buffer.split('\n'), callbacks);
    }
  };

  xhr.onerror = () => {
    callbacks.onError(new Error('서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해주세요.'));
  };

  xhr.ontimeout = () => {
    callbacks.onError(new Error('요청 시간이 초과되었습니다.'));
  };

  xhr.timeout = 360000;

  const body = JSON.stringify({
    user_id: params.userId,
    session_type: params.sessionType,
    message: params.message,
    history: params.history,
    session_id: params.sessionId,
  });
  // 토큰을 키체인에서 읽은 뒤 보낸다 (open 과 send 사이에만 헤더를 붙일 수 있다)
  void getToken().then((token) => {
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.send(body);
  });
};

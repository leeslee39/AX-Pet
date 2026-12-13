import { useEffect, useRef, useState } from 'react';
import { Animated, Dimensions, Easing, StyleSheet, View } from 'react-native';

import { type UserProfile } from './src/api/userApi';
import { requestCoaching } from './src/api/coachApi';
import { getGameState } from './src/api/gameApi';
import AgentScreen from './src/screens/AgentScreen';
import HatchScreen from './src/screens/HatchScreen';
import LandingScreen from './src/screens/LandingScreen';
import MainTabs from './src/screens/MainTabs';
import PermissionScreen from './src/screens/PermissionScreen';
import PersonaScreen from './src/screens/PersonaScreen';
import UserInfoScreen from './src/screens/UserInfoScreen';
import { ensureToken } from './src/api/auth';
import { loadPersona, savePersona } from './src/storage/personaStorage';

const { height } = Dimensions.get('window');

// 위로 올려 아래 레이어를 드러낸다 (인트로 → 챗).
const slideUp = (anim: Animated.Value, onDone?: () => void) => {
  Animated.timing(anim, {
    toValue: -height,
    duration: 700,
    easing: Easing.inOut(Easing.cubic),
    useNativeDriver: true,
  }).start(onDone);
};

// 화면 아래에서 위로 덮으며 들어온다 (챗 → 페르소나 → 코칭).
const slideIn = (anim: Animated.Value, onDone?: () => void) => {
  Animated.timing(anim, {
    toValue: 0,
    duration: 600,
    easing: Easing.inOut(Easing.cubic),
    useNativeDriver: true,
  }).start(onDone);
};

type PersonaStatus = 'hidden' | 'analyzing' | 'done';
// 페르소나 이후 단계: 펫 부화 → 메인 탭(지도/펫/코칭)
type PostPersona = 'none' | 'hatch' | 'main';

export default function App() {
  const [booting, setBooting] = useState(true);
  const [skipToCoaching, setSkipToCoaching] = useState(false);
  const [coachingUserId, setCoachingUserId] = useState('');
  const [postPersona, setPostPersona] = useState<PostPersona>('none');

  const [userProfile, setUserProfile] = useState<UserProfile | null>(null);
  const [agentActive, setAgentActive] = useState(false);
  const [personaStatus, setPersonaStatus] = useState<PersonaStatus>('hidden');
  const [personaText, setPersonaText] = useState('');

  const landingAnim = useRef(new Animated.Value(0)).current;
  const permissionAnim = useRef(new Animated.Value(0)).current;
  const userInfoAnim = useRef(new Animated.Value(0)).current;
  const personaAnim = useRef(new Animated.Value(height)).current; // 화면 아래 대기
  const hatchAnim = useRef(new Animated.Value(height)).current; // 화면 아래 대기
  const mainAnim = useRef(new Animated.Value(height)).current; // 화면 아래 대기

  useEffect(() => {
    (async () => {
      const stored = await loadPersona();
      if (stored) {
        setPersonaText(stored.text);
        setCoachingUserId(stored.userId);
        setSkipToCoaching(true);
        // 토큰 기능 이전에 가입한 사용자는 여기서 한 번 토큰을 받는다
        await ensureToken(stored.userId).catch((e) => console.log('[App] 토큰 확인 실패:', e));
        // 기존 사용자: 펫이 없으면 부화부터, 있으면 바로 메인. 서버 오류 시 메인으로.
        let hasPet = true;
        try {
          hasPet = (await getGameState(stored.userId)).pet !== null;
        } catch (e) {
          console.log('[App] game state 확인 실패:', e);
        }
        if (hasPet) {
          mainAnim.setValue(0);
          setPostPersona('main');
        } else {
          hatchAnim.setValue(0);
          setPostPersona('hatch');
        }
      }
      setBooting(false);
    })();
  }, [hatchAnim, mainAnim]);

  // 인트로 → 챗 흐름 (페르소나 미결정 사용자만)
  useEffect(() => {
    if (booting || skipToCoaching) return;
    const timer = setTimeout(() => slideUp(landingAnim), 2000);
    return () => clearTimeout(timer);
  }, [booting, skipToCoaching, landingAnim]);

  const handlePermissionComplete = () => slideUp(permissionAnim);

  const handleUserInfoComplete = (profile: UserProfile) => {
    setUserProfile(profile);
    slideUp(userInfoAnim, () => setAgentActive(true));
  };

  const handlePersonaStart = () => {
    setPersonaStatus('analyzing');
    slideIn(personaAnim);
  };

  const handlePersonaDone = (text: string) => {
    setPersonaText(text);
    setPersonaStatus('done');
    const uid = userProfile?.userId ?? '';
    setCoachingUserId(uid);
    void savePersona(uid, userProfile?.name ?? '', userProfile?.birthDate ?? null, text);
    void requestCoaching(uid); // 백그라운드 생성 시작
  };

  const handlePersonaContinue = () => {
    setPostPersona('hatch');
    slideIn(hatchAnim);
  };

  const handleHatchDone = () => {
    setPostPersona('main');
    slideIn(mainAnim);
  };

  if (booting) {
    return <View style={styles.root} />;
  }

  return (
    <View style={styles.root}>
      {/* 맨 아래: 에이전트(챗봇) */}
      <AgentScreen
        profile={userProfile}
        active={agentActive}
        onPersonaStart={handlePersonaStart}
        onPersonaDone={handlePersonaDone}
      />

      {/* 페르소나 페이지 (분석중 → 결과) */}
      {personaStatus !== 'hidden' && (
        <Animated.View style={[styles.layer, { transform: [{ translateY: personaAnim }] }]}>
          <PersonaScreen
            status={personaStatus === 'done' ? 'done' : 'analyzing'}
            text={personaText}
            onContinue={handlePersonaContinue}
          />
        </Animated.View>
      )}

      {/* 펫 부화 */}
      {postPersona !== 'none' && (
        <Animated.View style={[styles.layer, { transform: [{ translateY: hatchAnim }] }]}>
          <HatchScreen userId={coachingUserId} personaText={personaText} onDone={handleHatchDone} />
        </Animated.View>
      )}

      {/* 메인 탭 (지도 / 펫 / 코칭) */}
      {postPersona === 'main' && (
        <Animated.View style={[styles.layer, { transform: [{ translateY: mainAnim }] }]}>
          <MainTabs userId={coachingUserId} />
        </Animated.View>
      )}

      {/* 인트로 레이어들 (페르소나 직접 진입이 아닐 때만) */}
      {!skipToCoaching && (
        <>
          <Animated.View style={[styles.layer, { transform: [{ translateY: userInfoAnim }] }]}>
            <UserInfoScreen onComplete={handleUserInfoComplete} />
          </Animated.View>

          <Animated.View style={[styles.layer, { transform: [{ translateY: permissionAnim }] }]}>
            <PermissionScreen onComplete={handlePermissionComplete} />
          </Animated.View>

          <Animated.View style={[styles.layer, { transform: [{ translateY: landingAnim }] }]}>
            <LandingScreen />
          </Animated.View>
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#FFFFFF' },
  layer: { ...StyleSheet.absoluteFillObject },
});

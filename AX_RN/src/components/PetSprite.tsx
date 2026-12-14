import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Animated, Easing, View } from 'react-native';
import Rive, { Alignment, Fit, type RiveRef } from 'rive-react-native';

import { EGG_IMAGE, PET_IMAGES } from '../game/petImages';
import { EGG_RIVE, PET_RIVE, RIVE_STATE_MACHINE, type PetAction } from '../game/petRive';
import type { PetStage } from '../game/stages';
import PetAvatar from './PetAvatar';
import SkinnedPet, { type SkinnedPetHandle } from './SkinnedPet';

export type PetSpriteHandle = SkinnedPetHandle;

type Props = {
  species: string | null;
  stage: PetStage;
  size?: number;
  hungry?: boolean;
  walking?: boolean;
};

// 움직이는 펫. 우선순위:
//  1) Rive 파일(.riv)이 등록된 종 → 디자이너가 만든 Rive 뼈대 애니메이션
//  2) PNG 원화가 있는 종 → SkinnedPet (메시 + 자동 뼈대)
//  3) 그 밖 → SVG 원화에 몸 전체 숨쉬기·반응 동작
const PetSprite = forwardRef<PetSpriteHandle, Props>(function PetSprite(
  { species, stage, size = 160, hungry = false, walking = false },
  ref,
) {
  const riveSource = stage === 'egg' ? EGG_RIVE : species ? PET_RIVE[species] : undefined;
  const riveRef = useRef<RiveRef>(null);
  const png = stage === 'egg' ? EGG_IMAGE : species ? PET_IMAGES[species]?.[stage] : undefined;
  const skinnedRef = useRef<SkinnedPetHandle>(null);
  const useSkinned = !riveSource && !!png;
  const rigKey = stage === 'egg' ? 'egg' : `${species}_${stage}`;

  // ── 대체 애니메이션 (Rive 없을 때) ──
  const breathe = useRef(new Animated.Value(0)).current;
  const action = useRef(new Animated.Value(0)).current; // 0 → 1 동작 진행
  // 동작 종류가 바뀌면 보간 곡선을 다시 만들어야 하므로 state 로 둔다. nonce 는 같은 동작 반복 재생용.
  const [pending, setPending] = useState<{ kind: PetAction; nonce: number }>({ kind: 'tap', nonce: 0 });

  useEffect(() => {
    if (pending.nonce === 0) return;
    action.setValue(0);
    Animated.timing(action, {
      toValue: 1,
      duration: pending.kind === 'levelUp' ? 900 : 550,
      easing: Easing.linear,
      useNativeDriver: true,
    }).start();
  }, [pending, action]);

  useEffect(() => {
    if (riveSource || useSkinned) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(breathe, { toValue: 1, duration: 1400, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
        Animated.timing(breathe, { toValue: 0, duration: 1400, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [riveSource, useSkinned, breathe]);

  useEffect(() => {
    if (!riveSource) return;
    riveRef.current?.setInputState(RIVE_STATE_MACHINE, 'hungry', hungry);
    riveRef.current?.setInputState(RIVE_STATE_MACHINE, 'walking', walking);
  }, [riveSource, hungry, walking]);

  useImperativeHandle(
    ref,
    () => ({
      play: (kind: PetAction) => {
        if (riveSource) {
          riveRef.current?.fireState(RIVE_STATE_MACHINE, kind);
          return;
        }
        if (useSkinned) {
          skinnedRef.current?.play(kind);
          return;
        }
        setPending((prev) => ({ kind, nonce: prev.nonce + 1 }));
      },
      // 터치 놀이 세부 반응은 메시 펫만 (Rive·SVG 는 play 동작으로만 반응)
      look: (x: number, y: number) => skinnedRef.current?.look(x, y),
      rub: (s: number) => skinnedRef.current?.rub(s),
      squish: (on: boolean) => skinnedRef.current?.squish(on),
      release: () => skinnedRef.current?.release(),
    }),
    [riveSource, useSkinned],
  );

  if (riveSource) {
    return (
      <View style={{ width: size, height: size }}>
        <Rive
          ref={riveRef}
          source={riveSource}
          artboardName={stage}
          stateMachineName={RIVE_STATE_MACHINE}
          fit={Fit.Contain}
          alignment={Alignment.BottomCenter}
          style={{ width: size, height: size }}
          autoplay
        />
      </View>
    );
  }

  if (useSkinned && png) {
    return (
      <SkinnedPet
        key={rigKey}
        ref={skinnedRef}
        image={png}
        rigKey={rigKey}
        stage={stage}
        size={size}
        hungry={hungry}
        walking={walking}
      />
    );
  }

  // 숨쉬기: 아래를 기준으로 세로로 살짝 늘었다 줄었다 (배고프면 느리고 작게)
  const breatheAmp = hungry ? 0.012 : 0.03;
  const scaleY = breathe.interpolate({ inputRange: [0, 1], outputRange: [1, 1 + breatheAmp] });
  const scaleXBreath = breathe.interpolate({ inputRange: [0, 1], outputRange: [1, 1 - breatheAmp / 2] });

  // 동작: 모든 종류를 하나의 진행값(action)으로 만든다. 동작별 곡선은 actionKind로 고른다.
  const kind = pending.kind;
  const hop = action.interpolate({
    inputRange: [0, 0.2, 0.5, 0.8, 1],
    outputRange:
      kind === 'eat'
        ? [0, 0, 0, 0, 0]
        : kind === 'levelUp'
          ? [0, 6, -size * 0.25, 4, 0]
          : kind === 'happy'
            ? [0, 4, -size * 0.15, 2, 0]
            : [0, 0, -size * 0.05, 0, 0],
  });
  const squash = action.interpolate({
    inputRange: [0, 0.25, 0.5, 0.75, 1],
    outputRange: kind === 'eat' ? [1, 0.88, 1.06, 0.92, 1] : [1, 0.94, 1.04, 0.98, 1],
  });
  const tilt = action.interpolate({
    inputRange: [0, 0.25, 0.5, 0.75, 1],
    outputRange: kind === 'tap' || kind === 'talk' || kind === 'tickle' ? ['0deg', '-8deg', '8deg', '-4deg', '0deg'] : ['0deg', '0deg', '0deg', '0deg', '0deg'],
  });

  return (
    <View style={{ width: size, height: size, justifyContent: 'flex-end', alignItems: 'center' }}>
      <Animated.View
        style={{
          transform: [
            { translateY: hop },
            { translateY: size / 2 }, // 아래(발) 기준으로 늘리기
            { scaleY: Animated.multiply(scaleY, squash) },
            { scaleX: scaleXBreath },
            { translateY: -size / 2 },
            { rotate: tilt },
          ],
        }}
      >
        <PetAvatar species={species} stage={stage} size={size} />
      </Animated.View>
    </View>
  );
});

export default PetSprite;

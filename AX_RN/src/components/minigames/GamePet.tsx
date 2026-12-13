import { forwardRef } from 'react';
import { View } from 'react-native';

import type { PetState } from '../../api/gameApi';
import { PET_RIGS } from '../../game/petRigs';
import PetSprite, { type PetSpriteHandle } from '../PetSprite';

type Props = { pet: PetState; height: number; walking?: boolean };

// 게임용 펫 — 그림 여백과 상관없이 몸 높이가 height 가 되게 그리고, 발을 아래에 맞춘다.
// (원화는 성장 단계를 보여주려고 아기를 작게 그려 두어서, 그대로 쓰면 게임에서 너무 작다)
const GamePet = forwardRef<PetSpriteHandle, Props>(function GamePet({ pet, height, walking }, ref) {
  const [x0, y0, x1, y1] = PET_RIGS[pet.stage === 'egg' ? 'egg' : `${pet.species}_${pet.stage}`] ?? [0, 0, 512, 512];
  const size = (height * 512) / (y1 - y0);
  const k = size / 512;
  return (
    <View style={{ width: (x1 - x0) * k, height }} pointerEvents="none">
      <View style={{ position: 'absolute', left: -x0 * k, bottom: -(512 - y1) * k }}>
        <PetSprite ref={ref} species={pet.species} stage={pet.stage} size={size} walking={walking} />
      </View>
    </View>
  );
});

export default GamePet;

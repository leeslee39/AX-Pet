// Rive 애니메이션 레지스트리 — 디자이너가 만든 .riv 파일을 여기에 등록한다.
// 규격: AX_RN/docs/PET_RIVE_SPEC.md
// 등록 예) cloud_lamb: require('../../assets/pets/rive/cloud_lamb.riv'),
// 등록되지 않은 종은 SVG 원화 + 간단한 몸 전체 애니메이션으로 대신 보여준다.

export const PET_RIVE: Record<string, number> = {};

export const EGG_RIVE: number | null = null;

// 상태 머신 이름과 입력 이름 — .riv 파일과 반드시 같아야 한다.
export const RIVE_STATE_MACHINE = 'Pet';

export type PetAction = 'tap' | 'eat' | 'happy' | 'levelUp' | 'talk' | 'tickle';

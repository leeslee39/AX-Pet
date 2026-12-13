// 펫 성장 단계 — 백엔드 app/game/catalog.py STAGES 와 레벨 기준이 같아야 한다.

export type PetStage = 'egg' | 'hatching' | 'baby' | 'adult';

export const STAGES: { stage: PetStage; minLevel: number; label: string }[] = [
  { stage: 'egg', minLevel: 1, label: '알' },
  { stage: 'hatching', minLevel: 3, label: '반쯤 부화' },
  { stage: 'baby', minLevel: 5, label: '아기' },
  { stage: 'adult', minLevel: 15, label: '성체' },
];

export const stageOf = (level: number): PetStage => {
  let current: PetStage = 'egg';
  for (const s of STAGES) if (level >= s.minLevel) current = s.stage;
  return current;
};

export const stageLabel = (stage: PetStage) => STAGES.find((s) => s.stage === stage)?.label ?? '';

// 다음 단계까지 필요한 레벨 (마지막 단계면 null)
export const nextStage = (level: number) => STAGES.find((s) => s.minLevel > level) ?? null;

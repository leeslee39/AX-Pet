// 펫 16종 카탈로그 — 백엔드 healthcare-ai-poc/app/game/catalog.py 의 PET_SPECIES 와
// id·순서가 반드시 같아야 한다. index = consistency*8 + social*4 + planning*2 + energy.

export type PetSpecies = {
  id: string;
  name: string;
  trait: string;
  color: string; // 아트가 없을 때 임시 그림에 쓰는 대표색
  emoji: string; // 아트가 없을 때 임시 그림에 쓰는 기호
};

export const PET_SPECIES: PetSpecies[] = [
  { id: 'cloud_lamb', name: '몽실', trait: '느긋하게 쉬다가 마음이 동하면 움직이는 구름양', color: '#C9D6F2', emoji: '🐑' },
  { id: 'spark_ferret', name: '파직', trait: '갑자기 불붙으면 혼자 냅다 달리는 번개족제비', color: '#5CC8B8', emoji: '✨' },
  { id: 'note_owl', name: '부엉', trait: '계획표는 완벽, 실행은 내일부터인 수첩부엉이', color: '#B79B7A', emoji: '🦉' },
  { id: 'map_fox', name: '여울', trait: '혼자 코스를 짜서 몰래 뛰고 오는 지도여우', color: '#FF8A4C', emoji: '🦊' },
  { id: 'jelly_seal', name: '말랑', trait: '친구가 부르면 굴러가는 젤리물범', color: '#A8E0E8', emoji: '🦭' },
  { id: 'party_otter', name: '퐁당', trait: '다 같이 놀자며 판을 벌이는 파티수달', color: '#9C7456', emoji: '🦦' },
  { id: 'tea_panda', name: '다향', trait: '모임 일정은 챙기지만 쉬는 게 더 좋은 찻잎판다', color: '#8BBF7A', emoji: '🐼' },
  { id: 'captain_puffin', name: '퍼핀', trait: '단체 운동 계획을 짜고 앞장서는 대장퍼핀', color: '#FF6B4A', emoji: '🐧' },
  { id: 'moss_turtle', name: '이끼', trait: '천천히 하지만 절대 멈추지 않는 이끼거북', color: '#6FA86B', emoji: '🐢' },
  { id: 'wind_hare', name: '바람', trait: '매일 기분 따라 다른 길로 달리는 바람토끼', color: '#D8ECF7', emoji: '🐇' },
  { id: 'clock_hedgehog', name: '똑딱', trait: '정해진 시간에 조용히 루틴을 지키는 시계고슴도치', color: '#A88A6A', emoji: '🦔' },
  { id: 'summit_goat', name: '봉우리', trait: '혼자 목표 정상까지 차근차근 오르는 산양', color: '#E8E1D4', emoji: '🐐' },
  { id: 'bloom_koala', name: '꽃잎', trait: '친구들과 꾸준히 산책하며 수다 떠는 꽃코알라', color: '#F4B8C8', emoji: '🐨' },
  { id: 'drum_penguin', name: '둥둥', trait: '리듬 맞춰 다 같이 매일 움직이는 북치는펭귄', color: '#5A6B8C', emoji: '🐧' },
  { id: 'lantern_bear', name: '등불', trait: '모임을 꾸준히 챙기며 모두를 살피는 등불곰', color: '#E0A85A', emoji: '🐻' },
  { id: 'comet_corgi', name: '혜성', trait: '팀 훈련표대로 매일 달리는 에너지 혜성코기', color: '#F2A65A', emoji: '🐕' },
];

export const getSpecies = (id: string | null | undefined): PetSpecies | undefined =>
  PET_SPECIES.find((s) => s.id === id);

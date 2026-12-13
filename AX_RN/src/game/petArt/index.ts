import bloom_koala from './bloom_koala';
import captain_puffin from './captain_puffin';
import clock_hedgehog from './clock_hedgehog';
import cloud_lamb from './cloud_lamb';
import comet_corgi from './comet_corgi';
import drum_penguin from './drum_penguin';
import jelly_seal from './jelly_seal';
import lantern_bear from './lantern_bear';
import map_fox from './map_fox';
import moss_turtle from './moss_turtle';
import note_owl from './note_owl';
import party_otter from './party_otter';
import spark_ferret from './spark_ferret';
import summit_goat from './summit_goat';
import tea_panda from './tea_panda';
import wind_hare from './wind_hare';
import egg from './egg';

// 펫 아트 레지스트리 — species id → SVG XML 문자열.
// 아트가 없는 종은 PetAvatar 가 임시 그림(대표색 + 이모지)으로 대신 그린다.
// 아트 규격은 AX_RN/docs/PET_ART_SPEC.md 참고.

// SVG 아트는 PNG(src/game/petImages.ts)가 없을 때 쓰는 대체 그림이다.
// 성장 단계: 알(공용 EGG_ART) → 반쯤 부화 → 아기 → 성체. 레벨 기준은 src/game/stages.ts.
export type PetArt = {
  hatching: string; // 반쯤 부화 — 깨진 알 껍질 사이로 아기 얼굴이 보이는 모습
  baby: string; // 아기
  teen?: string; // 미사용 — 청소년 단계는 제외됨
  adult: string; // 성체
};

export const PET_ART: Record<string, PetArt> = {
  bloom_koala,
  captain_puffin,
  clock_hedgehog,
  cloud_lamb,
  comet_corgi,
  drum_penguin,
  jelly_seal,
  lantern_bear,
  map_fox,
  moss_turtle,
  note_owl,
  party_otter,
  spark_ferret,
  summit_goat,
  tea_panda,
  wind_hare,
};

export const EGG_ART: string | null = egg;

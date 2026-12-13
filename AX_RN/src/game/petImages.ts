// 펫 PNG 레지스트리 — scripts/gen_pet_images.mjs 가 assets/pets/png 를 읽어 자동 생성한다. 직접 수정하지 말 것.
import type { PetStage } from './stages';

export const PET_IMAGES: Record<string, Partial<Record<Exclude<PetStage, 'egg'>, number>>> = {
  bloom_koala: { hatching: require('../../assets/pets/png/bloom_koala_hatching.png'), baby: require('../../assets/pets/png/bloom_koala_baby.png'), adult: require('../../assets/pets/png/bloom_koala_adult.png') },
  captain_puffin: { hatching: require('../../assets/pets/png/captain_puffin_hatching.png'), baby: require('../../assets/pets/png/captain_puffin_baby.png'), adult: require('../../assets/pets/png/captain_puffin_adult.png') },
  clock_hedgehog: { hatching: require('../../assets/pets/png/clock_hedgehog_hatching.png'), baby: require('../../assets/pets/png/clock_hedgehog_baby.png'), adult: require('../../assets/pets/png/clock_hedgehog_adult.png') },
  cloud_lamb: { hatching: require('../../assets/pets/png/cloud_lamb_hatching.png'), baby: require('../../assets/pets/png/cloud_lamb_baby.png'), adult: require('../../assets/pets/png/cloud_lamb_adult.png') },
  comet_corgi: { hatching: require('../../assets/pets/png/comet_corgi_hatching.png'), baby: require('../../assets/pets/png/comet_corgi_baby.png'), adult: require('../../assets/pets/png/comet_corgi_adult.png') },
  drum_penguin: { hatching: require('../../assets/pets/png/drum_penguin_hatching.png'), baby: require('../../assets/pets/png/drum_penguin_baby.png'), adult: require('../../assets/pets/png/drum_penguin_adult.png') },
  jelly_seal: { hatching: require('../../assets/pets/png/jelly_seal_hatching.png'), baby: require('../../assets/pets/png/jelly_seal_baby.png'), adult: require('../../assets/pets/png/jelly_seal_adult.png') },
  lantern_bear: { hatching: require('../../assets/pets/png/lantern_bear_hatching.png'), baby: require('../../assets/pets/png/lantern_bear_baby.png'), adult: require('../../assets/pets/png/lantern_bear_adult.png') },
  map_fox: { hatching: require('../../assets/pets/png/map_fox_hatching.png'), baby: require('../../assets/pets/png/map_fox_baby.png'), adult: require('../../assets/pets/png/map_fox_adult.png') },
  moss_turtle: { hatching: require('../../assets/pets/png/moss_turtle_hatching.png'), baby: require('../../assets/pets/png/moss_turtle_baby.png'), adult: require('../../assets/pets/png/moss_turtle_adult.png') },
  note_owl: { hatching: require('../../assets/pets/png/note_owl_hatching.png'), baby: require('../../assets/pets/png/note_owl_baby.png'), adult: require('../../assets/pets/png/note_owl_adult.png') },
  party_otter: { hatching: require('../../assets/pets/png/party_otter_hatching.png'), baby: require('../../assets/pets/png/party_otter_baby.png'), adult: require('../../assets/pets/png/party_otter_adult.png') },
  spark_ferret: { hatching: require('../../assets/pets/png/spark_ferret_hatching.png'), baby: require('../../assets/pets/png/spark_ferret_baby.png'), adult: require('../../assets/pets/png/spark_ferret_adult.png') },
  summit_goat: { hatching: require('../../assets/pets/png/summit_goat_hatching.png'), baby: require('../../assets/pets/png/summit_goat_baby.png'), adult: require('../../assets/pets/png/summit_goat_adult.png') },
  tea_panda: { hatching: require('../../assets/pets/png/tea_panda_hatching.png'), baby: require('../../assets/pets/png/tea_panda_baby.png'), adult: require('../../assets/pets/png/tea_panda_adult.png') },
  wind_hare: { hatching: require('../../assets/pets/png/wind_hare_hatching.png'), baby: require('../../assets/pets/png/wind_hare_baby.png'), adult: require('../../assets/pets/png/wind_hare_adult.png') },
};

export const EGG_IMAGE: number | null = require('../../assets/pets/png/egg.png');

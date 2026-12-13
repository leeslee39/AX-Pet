import type { PetState } from '../../api/gameApi';

export type MiniGameProps = { pet: PetState; onDone: (stars: number) => void };

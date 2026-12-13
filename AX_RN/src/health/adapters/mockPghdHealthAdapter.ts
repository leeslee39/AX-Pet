import type {
  ActivityPGHD,
  PghdAdapterCapabilities,
  PghdHealthAdapter,
  PghdMetricType,
  PghdPermissionStatus,
  PghdReadWindow,
  PghdSample,
} from '../types';

const supportedMetricTypes: PghdMetricType[] = [
  'steps',
  'heartRate',
  'sleepMinutes',
];

const mockActivity: ActivityPGHD = {
  id: 'activity_mock_001',
  userId: 'test_user_001',
  source: 'mock',
  capturedAt: '2026-05-12T09:00:00.000Z',
  periodStart: '2026-05-12T00:00:00.000Z',
  periodEnd: '2026-05-12T23:59:59.999Z',
  timezone: 'Asia/Seoul',
  steps: 7420,
  distanceMeters: 5300,
  activeEnergyKcal: 310,
  exerciseMinutes: 35,
  workoutDone: true,
};

const mockSamples: PghdSample[] = [
  {
    id: 'mock-steps-001',
    metricType: 'steps',
    value: 7420,
    unit: 'count',
    startedAt: '2026-05-12T00:00:00.000Z',
    endedAt: '2026-05-12T23:59:59.999Z',
    source: 'mock',
  },
  {
    id: 'mock-heart-rate-001',
    metricType: 'heartRate',
    value: 68,
    unit: 'bpm',
    startedAt: '2026-05-12T08:30:00.000Z',
    endedAt: '2026-05-12T08:31:00.000Z',
    source: 'mock',
  },
  {
    id: 'mock-sleep-001',
    metricType: 'sleepMinutes',
    value: 425,
    unit: 'min',
    startedAt: '2026-05-11T15:10:00.000Z',
    endedAt: '2026-05-11T22:15:00.000Z',
    source: 'mock',
  },
];

const sevenDayDemoSteps = [7200, 6800, 5100, 3900, 2800, 4200, 6100];

const getTimezone = (): string => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Seoul';
  } catch {
    return 'Asia/Seoul';
  }
};

const formatDateId = (date: Date): string => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}${month}${day}`;
};

const startOfDay = (date: Date): Date => {
  const start = new Date(date);
  start.setHours(0, 0, 0, 0);
  return start;
};

const endOfDay = (date: Date): Date => {
  const end = new Date(date);
  end.setHours(23, 59, 59, 999);
  return end;
};

export const generateSevenDayDemoPghd = (
  userId: string,
  now: Date = new Date(),
): ActivityPGHD[] =>
  sevenDayDemoSteps.map((steps, index) => {
    const day = new Date(now);
    day.setDate(now.getDate() - (sevenDayDemoSteps.length - 1 - index));

    const periodStart = startOfDay(day);
    const periodEnd =
      index === sevenDayDemoSteps.length - 1 ? now : endOfDay(day);
    return {
      id: `activity_mock_${formatDateId(day)}`,
      userId,
      source: 'mock',
      capturedAt: periodEnd.toISOString(),
      periodStart: periodStart.toISOString(),
      periodEnd: periodEnd.toISOString(),
      timezone: getTimezone(),
      steps,
      distanceMeters: Math.round(steps * 0.72),
      activeEnergyKcal: Math.round(steps * 0.045),
      exerciseMinutes: Math.max(0, Math.round(steps / 90)),
      workoutDone: steps > 0,
    };
  });

const isInsideWindow = (sample: PghdSample, window: PghdReadWindow): boolean => {
  const sampleStart = new Date(sample.startedAt).getTime();
  return (
    sampleStart >= window.from.getTime() && sampleStart <= window.to.getTime()
  );
};

export const createMockPghdHealthAdapter = (): PghdHealthAdapter => ({
  async getCapabilities(): Promise<PghdAdapterCapabilities> {
    return {
      source: 'mock',
      supportedMetricTypes,
      isNativeIntegration: false,
    };
  },

  async requestPermissions(): Promise<PghdPermissionStatus> {
    return 'granted';
  },

  async generateActivity(): Promise<ActivityPGHD> {
    return { ...mockActivity };
  },

  async readSamples(window: PghdReadWindow): Promise<PghdSample[]> {
    const requestedMetricTypes = window.metricTypes ?? supportedMetricTypes;
    return mockSamples.filter(
      (sample) =>
        requestedMetricTypes.includes(sample.metricType) &&
        isInsideWindow(sample, window),
    );
  },
});

export const mockPghdHealthAdapter = createMockPghdHealthAdapter();

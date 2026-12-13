// 빌드 시 EXPO_PUBLIC_API_BASE_URL 로 덮어쓸 수 있다 (로컬 백엔드 테스트용). 기본은 운영 서버.
export const API_BASE_URL = process.env.EXPO_PUBLIC_API_BASE_URL ?? 'http://lees.iptime.org:8000';

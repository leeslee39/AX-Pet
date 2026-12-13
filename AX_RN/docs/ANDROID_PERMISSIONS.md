# Android 권한 전환 가이드

현재 앱은 iOS(HealthKit) 기준으로 구성되어 있습니다.
Android 빌드 시에는 아래 두 곳만 수정하면 됩니다.

---

## 변경 대상: `src/permissions/index.ts`

현재 (iOS 고정):
```ts
export const permissionAdapter =
  Platform.OS === 'ios' ? iosPermissionAdapter : androidPermissionAdapter;
```

`Platform.OS`가 런타임에 자동으로 분기되므로, **별도 수정 없이** Android 빌드 시 `androidPermissionAdapter`가 사용됩니다.

---

## Android 권한 항목 변경: `src/screens/PermissionScreen.tsx`

현재 헬스 항목 텍스트:
```ts
{ label: 'Apple Health 데이터', key: 'health' }
```

Android 빌드 시 변경:
```ts
{ label: 'Google Health Connect 데이터', key: 'health' }
```

또는 플랫폼에 따라 자동 분기:
```ts
import { Platform } from 'react-native';

const healthLabel =
  Platform.OS === 'ios' ? 'Apple Health 데이터' : 'Google Health Connect 데이터';
```

---

## Android 네이티브 설정 (`android/app/src/main/AndroidManifest.xml`)

Health Connect 사용 시 아래 권한을 추가해야 합니다:

```xml
<uses-permission android:name="android.permission.health.READ_STEPS" />
<uses-permission android:name="android.permission.health.READ_DISTANCE" />
<uses-permission android:name="android.permission.health.READ_ACTIVE_CALORIES_BURNED" />
<uses-permission android:name="android.permission.health.READ_EXERCISE" />
<uses-permission android:name="android.permission.ACCESS_FINE_LOCATION" />
```

---

## iOS 네이티브 설정 (`ios/AX_RN/Info.plist`)

현재 적용:
```xml
<key>NSHealthShareUsageDescription</key>
<string>건강 데이터를 기반으로 개인화된 인사이트를 제공합니다</string>
<key>NSLocationWhenInUseUsageDescription</key>
<string>현재 위치를 기반으로 활동을 분석합니다</string>
```

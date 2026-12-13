import { Platform } from 'react-native';

import { androidPermissionAdapter } from './androidPermissions';
import { iosPermissionAdapter } from './iosPermissions';
export type { PermissionAdapter, PermissionResult } from './types';

export const permissionAdapter =
  Platform.OS === 'ios' ? iosPermissionAdapter : androidPermissionAdapter;

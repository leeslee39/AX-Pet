import { registerRootComponent } from 'expo';

// Background task must be defined before registerRootComponent
import './src/health/backgroundTracker/noonSyncTask';
import './src/game/walkEngine';

import App from './App';

// registerRootComponent calls AppRegistry.registerComponent('main', () => App);
// It also ensures that whether you load the app in Expo Go or in a native build,
// the environment is set up appropriately
registerRootComponent(App);

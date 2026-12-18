import type { CapacitorConfig } from '@capacitor/cli';

// For a remotely hosted combined deployment, use the full LearnLive URL,
// for example https://school.example/learnlive/ (not the AuraScan root).
const serverUrl = process.env.CAPACITOR_SERVER_URL?.trim();

const config: CapacitorConfig = {
  appId: 'com.learnlive.app',
  appName: 'LearnLive',
  webDir: 'dist-android',
  backgroundColor: '#f6f7fb',
  android: { allowMixedContent: false },
  ...(serverUrl ? { server: { url: serverUrl, cleartext: false } } : {}),
};

export default config;

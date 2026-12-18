import { defineConfig, loadEnv, type UserConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// The normal LearnLive build uses `/`. The combined build uses `/learnlive/`
// so AuraScan can keep its original root routes on the same server. Android
// uses relative asset URLs because its local web assets are not served at `/`.
export default defineConfig(async ({ mode }): Promise<UserConfig> => {
  const plugins: NonNullable<UserConfig['plugins']> = [react(), tailwindcss()];
  try {
    // @ts-expect-error The optional source-tag module is not present in this checkout.
    const m = await import('./.vite-source-tags.js');
    plugins.push(m.sourceTags());
  } catch {
    // The optional plugin is not required for application builds.
  }

  const env = loadEnv(mode, process.cwd(), ['VITE_', 'NEXT_PUBLIC_']);
  const processEnvDefines: Record<string, string> = {};
  for (const [key, value] of Object.entries(env)) {
    processEnvDefines[`process.env.${key}`] = JSON.stringify(value);
  }

  const auraTarget = process.env.AURASCAN_INTERNAL_URL || 'http://127.0.0.1:8000';
  return {
    base: mode === 'combined' ? '/learnlive/' : mode === 'android' ? './' : '/',
    server: {
      host: '0.0.0.0',
      allowedHosts: true,
      fs: {
        // Quarantine privacy: the dev file server must never serve private
        // AuraScan data (submission attachments, face images, vault keys).
        deny: ['**/aurascan/data/**', '**/aurascan/data'],
      },
      proxy: {
        // These are server-side development proxies; browser code never calls
        // a sandbox localhost URL. Combined production uses server.mjs instead.
        '/api/learn-live': { target: auraTarget, changeOrigin: true },
        '/api/school-hub': { target: auraTarget, changeOrigin: true },
      },
    },
    plugins,
    envPrefix: ['VITE_', 'NEXT_PUBLIC_'],
    define: processEnvDefines,
  }
})

import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';

// The preview reuses the real Remotion composition from ../remotion/src.
// dedupe makes those files use this app's single copy of react/remotion.
export default defineConfig({
  plugins: [react()],
  resolve: {
    dedupe: ['react', 'react-dom', 'remotion', '@remotion/transitions', '@remotion/player', '@remotion/gif'],
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8765',
      '/jobs': 'http://127.0.0.1:8765',
      '/out': 'http://127.0.0.1:8765',
    },
    fs: {allow: ['..']},
  },
});

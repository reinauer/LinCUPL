// SPDX-License-Identifier: BSD-2-Clause
import { defineConfig } from 'vite';
export default defineConfig({
  base: './',
  build: { emptyOutDir: true, chunkSizeWarningLimit: 4500 },
});

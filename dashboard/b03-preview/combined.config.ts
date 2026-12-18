import {defineConfig} from '@playwright/test';
// Combined B01 HTTP envelope integration; a local Vite development server serves
// the deterministic generated wire fixture without copying it into production dist.
export default defineConfig({
  testDir:'../tests',testMatch:'b03-combined.spec.ts',
  use:{baseURL:'http://127.0.0.1:4184',viewport:{width:1440,height:1000}},
  webServer:{command:'npm run dev -- --port 4184 --strictPort',url:'http://127.0.0.1:4184',reuseExistingServer:false},
  reporter:'list'
});

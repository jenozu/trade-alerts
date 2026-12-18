import {defineConfig} from '@playwright/test';
export default defineConfig({
  testDir:'.',testMatch:'report.spec.ts',
  use:{baseURL:'http://127.0.0.1:4183',viewport:{width:1440,height:1000}},
  webServer:{command:'npm run dev -- --port 4183 --strictPort',url:'http://127.0.0.1:4183/b03-preview/',reuseExistingServer:false},
  reporter:'list'
});

import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  use: {baseURL: 'http://demo.test', trace: 'retain-on-failure'},
  projects: [
    {name: 'desktop', use: {viewport: {width: 1440, height: 1050}}},
    {name: 'phone', use: {viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true}},
  ],
});

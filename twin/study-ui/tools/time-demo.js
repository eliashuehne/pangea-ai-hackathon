// Shows the place the bar keeps for a third ground and for the time of day. The twin offers neither yet,
// so this page hands the surface a demo offer through ctx.shared, the way a part of the twin would.
const { chromium } = require('playwright-core');
(async () => {
  const browser = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message.slice(0, 200)));
  await page.goto('http://localhost:8823/twin/?skin=o2&world=w3');
  await page.waitForSelector('body[data-ready="1"]', { timeout: 180000 });
  await page.evaluate(() => {
    const t = window.twin;
    t.shared.time = {
      options: [{ id: 'day', label: 'Day', icon: 'day' }, { id: 'golden', label: 'Evening light', icon: 'golden' }, { id: 'night', label: 'Night', icon: 'night' }],
      value: 'day',
      get() { return this.value; },
      set(id) { this.value = id; t.set({}, { instant: true }); }
    };
    t.shared.grounds = [{ id: 'city3d', label: '3D city', icon: 'city3d', title: 'Photorealistic 3D city', active: () => false, set() {} }];
    t.set({}, { instant: true });
  });
  await page.waitForTimeout(600);
  await page.click('button[data-time="golden"]');
  await page.waitForTimeout(400);
  const facts = await page.evaluate(() => ({
    grounds: [...document.querySelectorAll('button[data-ground]')].map((b) => b.getAttribute('aria-label') + (b.classList.contains('on') ? '*' : '')),
    times: [...document.querySelectorAll('button[data-time]')].map((b) => b.getAttribute('aria-label') + (b.classList.contains('on') ? '*' : '')),
    barWidth: Math.round(document.querySelector('.o2-bar').getBoundingClientRect().width),
    words: (document.querySelector('.o2-bar').innerText.match(/[\p{L}\p{N}][\p{L}\p{N}.,:'’\-]*/gu) || []).length
  }));
  await page.screenshot({ path: process.argv[2] });
  // the bar alone, enlarged
  const box = await page.locator('.o2-bar').boundingBox();
  await page.screenshot({ path: process.argv[3], clip: { x: Math.max(0, box.x - 24), y: box.y - 24, width: Math.min(1920, box.width + 48), height: box.height + 48 } });
  console.log(JSON.stringify(facts), '| errors', errors.length);
  await browser.close();
})().catch((e) => { console.error('FAIL', e.message.split('\n')[0]); process.exit(1); });

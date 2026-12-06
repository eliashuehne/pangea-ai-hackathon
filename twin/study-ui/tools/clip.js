// Records a short clip of the surface "one bar" in the real twin: worst case, plan, object with receipt, flight.
// usage: node clip.js <outdir> [ground]
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const fs = require('fs');
const out = process.argv[2];
const ground = process.argv[3] || 'light';
const W = 1920;
const H = 1080;

(async () => {
  const browser = await chromium.launch({
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    // the window has to be at least as large as the page, or the recording cuts the bottom off
    args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist', '--window-size=1600,980']
  });
  const context = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, recordVideo: { dir: out, size: { width: W, height: H } } });
  // a pointer for the recording, because a headless browser draws no cursor
  await context.addInitScript(() => {
    window.addEventListener('DOMContentLoaded', () => {
      const c = document.createElement('div');
      c.style.cssText = 'position:fixed;z-index:99;left:0;top:0;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:rgba(10,108,255,.28);border:2px solid rgba(10,108,255,.9);pointer-events:none;transition:transform .12s;transform:translate(-100px,-100px)';
      document.body.appendChild(c);
      let x = -100, y = -100;
      const put = (s = 1) => (c.style.transform = `translate(${x}px,${y}px) scale(${s})`);
      window.addEventListener('mousemove', (e) => { x = e.clientX; y = e.clientY; put(); }, true);
      window.addEventListener('mousedown', () => put(0.7), true);
      window.addEventListener('mouseup', () => put(1), true);
    });
  });
  const page = await context.newPage();
  // The window of a headless Chrome is as large as the page, but about 90 px of it are the browser's own bar.
  // Without a larger window the recording cuts the bottom of the page off.
  const cdp = await context.newCDPSession(page);
  const { windowId } = await cdp.send('Browser.getWindowForTarget');
  await cdp.send('Browser.setWindowBounds', { windowId, bounds: { width: W, height: H + 87 } });
  console.log('window', JSON.stringify((await cdp.send('Browser.getWindowForTarget')).bounds));
  const problems = [];
  page.on('pageerror', (e) => problems.push(e.message.slice(0, 200)));
  await page.goto(`http://localhost:8823/twin/?skin=o2${ground === 'photo' ? '&aerial=1' : ''}`);
  await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
  const t0 = Date.now();
  const mark = [];
  const at = (name) => mark.push([name, ((Date.now() - t0) / 1000).toFixed(1)]);
  const moveTo = async (sel) => {
    const b = await page.locator(sel).first().boundingBox();
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 28 });
    await page.waitForTimeout(250);
    return b;
  };
  const click = async (sel) => {
    await moveTo(sel);
    await page.mouse.down();
    await page.waitForTimeout(60);
    await page.mouse.up();
  };
  const fly = (id, s) => page.evaluate(([sid, d]) => {
    const sc = window.twin.shared.tour.scenes.find((x) => x.id === sid);
    window.twin.view.flyTo(sc._end, { duration_s: d });
  }, [id, s]);

  if (ground === 'photo') await page.waitForFunction(() => { const l = window.twin.deckgl.props.layers.find((x) => x.id === 'photo-pnoa'); return l && l.isLoaded; }, null, { timeout: 60000 }).catch(() => {});
  await page.mouse.move(W / 2, H * 0.62);
  await page.waitForTimeout(1800);
  at('start');

  // the river flood plays, the statement changes
  await fly('riverbed', 3.5);
  await click('#ctl-river');
  at('river on');
  await page.waitForTimeout(7500);

  // a number opens its receipt
  await click('#say .lead .num');
  at('receipt');
  await page.waitForTimeout(3200);

  // today against plan
  await click('#mode-plan');
  at('plan');
  await page.waitForTimeout(5200);
  await click('#ctl-river');
  await fly('district', 3.5);
  await page.waitForTimeout(4200);

  // an object with its numbers
  await page.mouse.move(W / 2, H / 2, { steps: 28 });
  for (let i = 0; i < 6; i++) {
    await page.mouse.down();
    await page.waitForTimeout(60);
    await page.mouse.up();
    if (await page.waitForSelector('#card-close', { timeout: 2000 }).then(() => true, () => false)) break;
  }
  at('district');
  await page.waitForTimeout(2600);
  await click('#say .lead .num[data-call]');
  await page.waitForTimeout(3200);
  await click('#card-close');

  // the flight
  await click('#flight');
  at('flight');
  await page.waitForTimeout(11000);
  at('end');
  await context.close();
  const video = await page.video().path();
  fs.writeFileSync(`${out}/marks-${ground}.json`, JSON.stringify({ video, mark, problems }, null, 1));
  console.log(video, JSON.stringify(mark), 'problems', problems.length);
  await browser.close();
})().catch((e) => {
  console.error('FAIL', e);
  process.exit(1);
});

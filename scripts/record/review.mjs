// Writes review.html into the out dir of a night of takes: every take of the list with its film, poster,
// strip, what it shows, where it starts and ends (takes that end and start on the same anchor cut together)
// and whether it is recorded yet. A tick per take is kept in the browser, and the picked ids can be copied.
//
// usage: node scripts/record/review.mjs <takes.json> <out dir>
import fs from 'fs';
import path from 'path';
const [takesFile, outDir] = process.argv.slice(2);
const doc = JSON.parse(fs.readFileSync(takesFile, 'utf8'));
const done = new Map();
try { for (const line of fs.readFileSync(path.join(outDir, 'manifest.jsonl'), 'utf8').split('\n')) if (line.trim()) { const r = JSON.parse(line); done.set(r.id, r); } } catch {}
const extra = fs.existsSync(path.join(outDir, 'extras.json')) ? JSON.parse(fs.readFileSync(path.join(outDir, 'extras.json'), 'utf8')) : [];
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const has = (f) => fs.existsSync(path.join(outDir, f));
const time = (t) => ({ day: 'Day', golden: 'Golden hour', night: 'Night' }[t] || 'Day');
const card = (t) => {
  const r = done.get(t.id);
  const ok = r && has(`${t.id}.mp4`);
  const v = ok ? `<video controls preload="none" playsinline muted poster="${esc(t.id)}.jpg" src="${esc(t.id)}.mp4"></video>` : `<div class="wait">${t.skip ? 'Not in tonight’s run' : 'Not recorded yet'}</div>`;
  const strip = ok && has(`${t.id}_strip.jpg`) ? `<img class="strip" loading="lazy" src="${esc(t.id)}_strip.jpg" alt="">` : '';
  return `<article class="take${ok ? '' : ' pending'}" id="${esc(t.id)}">
  ${v}${strip}
  <div class="meta">
    <label class="pick"><input type="checkbox" data-id="${esc(t.id)}"> <span>${esc(t.id)}</span></label>
    <h3>${esc(t.title)}</h3>
    <p>${esc(t.what)}</p>
    <dl>
      <dt>Length</dt><dd>${t.duration_s} s${t.kind === 'tour' ? ` (of which ${t.lead_s ?? 2.5} s still at the start)` : ''}</dd>
      <dt>Light</dt><dd>${time(t.time)}</dd>
      <dt>Starts on</dt><dd>${esc(t.in || '')}</dd>
      <dt>Ends on</dt><dd>${esc(t.out || '')}</dd>
      ${ok ? `<dt>Recorded</dt><dd>${esc(new Date(r.done_at).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Los_Angeles' }))}, ${r.per_frame_ms} ms per frame</dd>` : ''}
    </dl>
  </div>
</article>`;
};
const groups = [];
for (const t of doc.takes) { let g = groups.find((x) => x.name === t.group); if (!g) groups.push((g = { name: t.group, takes: [] })); g.takes.push(t); }
const n = doc.takes.filter((t) => done.has(t.id)).length;
const html = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Night takes</title>
<style>
:root { --bg: #f6f4ef; --card: #ffffff; --ink: #1f2328; --muted: #6b6f76; --line: #e3dfd6; --accent: #009e73; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg: #16181b; --card: #1f2226; --ink: #ecebe8; --muted: #a0a4ab; --line: #30343a; --accent: #19b383; } }
:root[data-theme="dark"] { --bg: #16181b; --card: #1f2226; --ink: #ecebe8; --muted: #a0a4ab; --line: #30343a; --accent: #19b383; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
header { padding: 28px 24px 8px; max-width: 1500px; margin: 0 auto; }
h1 { font-size: 22px; margin: 0 0 6px; font-weight: 600; }
header p { margin: 0 0 10px; color: var(--muted); max-width: 900px; }
.bar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-top: 10px; }
.bar button { font: inherit; padding: 6px 12px; border-radius: 8px; border: 1px solid var(--line); background: var(--card); color: var(--ink); cursor: pointer; }
.bar output { color: var(--muted); }
section { max-width: 1500px; margin: 0 auto; padding: 8px 24px 24px; }
h2 { font-size: 17px; font-weight: 600; margin: 22px 0 12px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 440px), 1fr)); gap: 16px; }
.take { background: var(--card); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.take video, .wait { display: block; width: 100%; aspect-ratio: 16 / 9; background: #d9d4c9; }
.wait { display: grid; place-items: center; color: var(--muted); font-size: 14px; }
.strip { display: block; width: 100%; border-top: 1px solid var(--line); }
.meta { padding: 12px 14px 14px; }
.pick { display: inline-flex; gap: 6px; align-items: center; font: 12px ui-monospace, Menlo, monospace; color: var(--muted); }
.pick input { accent-color: var(--accent); width: 16px; height: 16px; }
h3 { font-size: 15px; margin: 6px 0 4px; font-weight: 600; }
.meta p { margin: 0 0 8px; color: var(--muted); }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 2px 12px; margin: 0; font-size: 13px; }
dt { color: var(--muted); } dd { margin: 0; }
.pending { opacity: 0.6; }
</style></head><body>
<header>
  <h1>Night takes</h1>
  <p>${esc(doc.intro || '')}</p>
  <p>${n} of ${doc.takes.length} takes recorded. Every take holds still for about 2.5 seconds at its start and 3 seconds at its end, so it can be cut or dissolved there. Takes that end and start on the same anchor cut together without a jump.</p>
  <div class="bar"><button id="copy">Copy picked ids</button><output id="count"></output></div>
</header>
${groups.map((g) => `<section><h2>${esc(g.name)}</h2><div class="grid">${g.takes.map(card).join('\n')}</div></section>`).join('\n')}
${extra.length ? `<section><h2>Assembled from takes</h2><div class="grid">${extra.map((e) => `<article class="take"><video controls preload="none" playsinline muted ${e.poster ? `poster="${esc(e.poster)}"` : ''} src="${esc(e.file)}"></video><div class="meta"><h3>${esc(e.title)}</h3><p>${esc(e.what)}</p></div></article>`).join('\n')}</div></section>` : ''}
<script>
(() => {
  const KEY = 'night-takes-picked';
  let picked = [];
  try { picked = JSON.parse(localStorage.getItem(KEY) || '[]'); } catch {}
  const boxes = [...document.querySelectorAll('input[data-id]')];
  const show = () => { document.getElementById('count').textContent = picked.length ? picked.length + ' picked' : ''; };
  for (const b of boxes) {
    b.checked = picked.includes(b.dataset.id);
    b.addEventListener('change', () => {
      picked = boxes.filter((x) => x.checked).map((x) => x.dataset.id);
      try { localStorage.setItem(KEY, JSON.stringify(picked)); } catch {}
      show();
    });
  }
  document.getElementById('copy').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(picked.join(', ')); document.getElementById('count').textContent = 'Copied: ' + picked.join(', '); } catch { prompt('Picked takes', picked.join(', ')); }
  });
  show();
})();
</script>
</body></html>
`;
fs.writeFileSync(path.join(outDir, 'review.html.part'), html);
fs.renameSync(path.join(outDir, 'review.html.part'), path.join(outDir, 'review.html'));

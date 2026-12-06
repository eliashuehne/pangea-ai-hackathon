// Small helpers of the surface: escaping, key names, a clock, icons, and writing HTML only on change.

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const keyLabel = (k) => ({ space: 'Space', left: '←', right: '→', up: '↑', down: '↓', escape: 'Esc', pagedown: 'Page down', pageup: 'Page up' }[k] || String(k).toUpperCase());
export const clock = (s) => `${Math.floor(Math.max(0, Math.round(s)) / 60)}:${String(Math.max(0, Math.round(s)) % 60).padStart(2, '0')}`;

/** Returns write(node, html): it writes only when the HTML changed, so hover states and transitions survive an update. */
export function writer() {
  const written = new Map();
  return (node, html) => {
    if (written.get(node) === html) return false;
    written.set(node, html);
    node.innerHTML = html;
    return true;
  };
}

const svg = (d, extra = '') => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${d}</svg>`;
const wave = (y) => `<path d="M3 ${y}c1.8 0 1.8-1.6 3.6-1.6s1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6 1.8 1.6 3.6 1.6 1.8-1.6 3.6-1.6"/>`;

/** One stroke weight for every icon. The keys are ids of worst cases, of grounds and of times of day. */
export const ICON = {
  // worst cases
  river: svg(wave(8.5) + wave(13.3) + wave(18.1)),
  coast: svg(wave(17.5) + wave(21) + '<path d="M12 12V3.5"/><path d="M8.5 7 12 3.5 15.5 7"/>'),
  fire: svg('<path d="M12 3c.6 3.2 4.8 4.7 4.8 9.6a4.8 4.8 0 0 1-9.6 0c0-1.7.6-3 1.7-4.1.2 1.5.9 2.3 1.7 2.5C10.3 8.3 10.6 5.3 12 3Z"/>'),
  heat: svg('<path d="M10 13.6V5.2a2 2 0 1 1 4 0v8.4a4 4 0 1 1-4 0Z"/><path d="M12 9v7.2"/>'),
  // grounds
  model: svg('<path d="M3.5 20.5h17"/><path d="M5.5 20.5v-8h5v8"/><path d="M10.5 20.5V5.5h5.5v15"/><path d="M16 20.5v-9.500h3v9.5"/>'),
  map: svg('<path d="m3.500 6.500 5.500-2 6 2 5.500-2v13l-5.500 2-6-2-5.500 2v-13Z"/><path d="M9 4.500v13M15 6.500v13"/>'),
  aerial: svg('<rect x="3.5" y="4.5" width="17" height="15" rx="3"/><path d="m3.800 16.200 4.700-4.700 3.600 3.600 2.700-2.700 5.400 5.400"/><circle cx="15.600" cy="9" r="1.300"/>'),
  city3d: svg('<path d="m12 3 8 4.500v9L12 21l-8-4.500v-9L12 3Z"/><path d="M12 12 4 7.500M12 12l8-4.500M12 12v9"/>'),
  // times of day
  day: svg('<circle cx="12" cy="12" r="3.600"/><path d="M12 3.200v2M12 18.800v2M3.200 12h2M18.800 12h2M5.800 5.800l1.400 1.400M16.800 16.800l1.400 1.400M5.800 18.200l1.400-1.400M16.800 7.200l1.400-1.400"/>'),
  golden: svg('<path d="M3 17.500h18"/><path d="M7.500 17.500a4.500 4.500 0 0 1 9 0"/><path d="M12 7.500v2M5.600 11.100l1.400 1.400M18.400 11.100 17 12.500M8 21h8"/>'),
  night: svg('<path d="M19.500 14.200A7.800 7.800 0 0 1 9.800 4.500a7.800 7.800 0 1 0 9.700 9.700Z"/>'),
  // controls
  play: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M8 5.3v13.4a.8.8 0 0 0 1.2.7l10.600-6.700a.8.8 0 0 0 0-1.400L9.200 4.600A.8.8 0 0 0 8 5.300Z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="6.5" y="5" width="3.8" height="14" rx="1.2" fill="currentColor"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.2" fill="currentColor"/></svg>',
  more: '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="5.5" cy="12" r="1.7" fill="currentColor"/><circle cx="12" cy="12" r="1.7" fill="currentColor"/><circle cx="18.5" cy="12" r="1.7" fill="currentColor"/></svg>',
  close: svg('<path d="m6.500 6.500 11 11M17.500 6.500l-11 11"/>', 'width="15" height="15"'),
  chevron: svg('<path d="m9.500 6 6 6-6 6"/>', 'width="16" height="16"'),
  check: svg('<path d="m5.500 12.500 4.200 4.200 8.800-9.400"/>', 'width="14" height="14" stroke-width="2.400"'),
  sparkle: svg('<path d="M12 3l1.9 5.3L19 10.2l-5.1 1.9L12 17.5l-1.9-5.4L5 10.2l5.1-1.9L12 3Z"/><path d="M19 3.5v3M20.5 5h-3"/>', 'width="14" height="14"'),
  chat: svg('<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5Z"/>', 'width="18" height="18"')
};

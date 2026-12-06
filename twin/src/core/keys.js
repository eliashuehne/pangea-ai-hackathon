// One keyboard registry, so the help overlay can list every key and no two modules fight over one.
// Key names: single characters in lower case ('1', 'p', '?'), 'space', 'left', 'right', 'up', 'down', 'escape', 'enter'.

export function createKeys() {
  const handlers = new Map();

  function nameOf(e) {
    const k = e.key;
    if (k === ' ' || k === 'Spacebar') return 'space';
    if (k.startsWith('Arrow')) return k.slice(5).toLowerCase();
    return k.toLowerCase();
  }

  window.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
    const h = handlers.get(nameOf(e));
    if (!h) return;
    e.preventDefault();
    h.fn(e);
  });

  return {
    /** Register a key. A later registration for the same key replaces the earlier one. */
    on(key, fn, description = '') {
      handlers.set(String(key).toLowerCase(), { fn, description });
    },
    list() {
      return [...handlers].map(([key, h]) => ({ key, description: h.description }));
    }
  };
}

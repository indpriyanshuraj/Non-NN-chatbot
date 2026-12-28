// aira · src/lib/storage.ts
// (auto-split from the single-file build; edit freely)

/* ---------- storage (IndexedDB, memory fallback) ---------- */
export const Store = {
  db: null, mem: {}, mode: 'idb',
  async open() {
    try {
      await new Promise((res, rej) => {
        const r = indexedDB.open('aira-db', 1);
        r.onupgradeneeded = e => {
          const d = e.target.result;
          if (!d.objectStoreNames.contains('kv')) d.createObjectStore('kv');
          if (!d.objectStoreNames.contains('files')) d.createObjectStore('files');
        };
        r.onsuccess = () => { Store.db = r.result; res(); };
        r.onerror = () => rej(r.error);
        setTimeout(() => rej(new Error('idb timeout')), 4000);
      });
    } catch (e) { this.mode = 'mem'; }
  },
  m(store) { return (this.mem[store] = this.mem[store] || {}); },
  req(store, mode, fn) {
    if (this.mode === 'mem') return Promise.resolve(fn(null, this.m(store)));
    return new Promise((res, rej) => {
      let r;
      try {
        const t = this.db.transaction(store, mode), s = t.objectStore(store);
        r = fn(s);
      } catch (e) { return rej(e); }
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    });
  },
  get(store, key) {
    if (this.mode === 'mem') return Promise.resolve(this.m(store)[key]);
    return this.req(store, 'readonly', s => s.get(key));
  },
  set(store, key, val) {
    if (this.mode === 'mem') { this.m(store)[key] = val; return Promise.resolve(); }
    return this.req(store, 'readwrite', s => s.put(val, key)).then(() => {});
  },
  del(store, key) {
    if (this.mode === 'mem') { delete this.m(store)[key]; return Promise.resolve(); }
    return this.req(store, 'readwrite', s => s.delete(key)).then(() => {});
  },
  keys(store) {
    if (this.mode === 'mem') return Promise.resolve(Object.keys(this.m(store)));
    return this.req(store, 'readonly', s => s.getAllKeys());
  },
  async keysMatching(store, prefix) {
    const all = await this.keys(store);
    return all.filter(k => typeof k === 'string' && k.startsWith(prefix));
  },
  async delMatching(store, prefix) {
    for (const k of await this.keysMatching(store, prefix)) await this.del(store, k);
  },
  clear(store) {
    if (this.mode === 'mem') { this.mem[store] = {}; return Promise.resolve(); }
    return this.req(store, 'readwrite', s => s.clear()).then(() => {});
  },
};


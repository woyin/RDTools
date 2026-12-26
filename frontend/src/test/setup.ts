import '@testing-library/jest-dom/vitest';

// Node 25+ exposes an experimental `localStorage` global that is undefined
// unless started with a persistence flag. Install a deterministic in-memory
// implementation for Vitest so browser-facing hooks behave consistently.
const storageData = new Map();
const testStorage = {
  getItem: (key: string) => storageData.has(key) ? storageData.get(key) : null,
  setItem: (key: string, value: string) => storageData.set(String(key), String(value)),
  removeItem: (key: string) => storageData.delete(key),
  clear: () => storageData.clear(),
  key: (index: number) => Array.from(storageData.keys())[index] ?? null,
  get length() { return storageData.size; },
};
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: testStorage,
});
if (typeof window !== 'undefined') {
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: testStorage,
  });
}

// Compile-time boundary. A URL, user role or storage key cannot enable staff access.
export const guest = import.meta.env.MODE === "guest";
// Both pages share an origin. Keep guest retry and Winter Lab IDs out of the
// signed-in session, even when the visitor switches modes in the same tab.
const memory = new Map<string,string>();
export const tabStore = guest ? {
  getItem: (key:string) => memory.get(key) ?? null,
  setItem: (key:string, value:string) => { memory.set(key,value); },
  removeItem: (key:string) => { memory.delete(key); }
} : sessionStorage;

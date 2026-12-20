import { readdirSync, writeFileSync, readFileSync } from "node:fs";
import { createHash } from "node:crypto";

const files = ["/index.html", "/app.webmanifest", "/favicon.svg", "/icon-180.png",
  "/icon-192.png", "/icon-512.png", "/maskable.png",
  ...readdirSync("dist/assets").filter(name => /\.(css|js)$|-latin-\d+-(normal|italic)-[\w-]+\.woff2$/.test(name))
    .map(name => "/assets/" + name)];
const hash = createHash("sha256");
for (const file of files) hash.update(file).update(readFileSync("dist" + file));
writeFileSync("dist/sw.js", `
const name = "bakeslot-shell-${hash.digest("hex")}";
const files = ${JSON.stringify(files)};
self.addEventListener("install", event => event.waitUntil(
  caches.open(name).then(cache => cache.addAll(files))
));
self.addEventListener("activate", event => event.waitUntil(
  caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("bakeslot-shell-") && k !== name)
    .map(k => caches.delete(k))))
));
self.addEventListener("fetch", event => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || url.search) return;
  const path = url.pathname === "/" ? "/index.html" : url.pathname;
  if (!files.includes(path)) return;
  event.respondWith((async () => {
    const cached = await (await caches.open(name)).match(path);
    if (path !== "/index.html" && cached) return cached;
    try { return await fetch(req); }
    catch (error) { if (cached) return cached; throw error; }
  })());
});
`);

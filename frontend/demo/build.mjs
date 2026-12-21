// Ship only the pure scheduling modules. No deploy configuration or data snapshots.
import {copyFileSync, readFileSync, writeFileSync, mkdirSync} from "node:fs";
import {createHash} from "node:crypto";

const out = "dist/demo";
const rt = out + "/runtime";
mkdirSync(rt, {recursive: true});
for (const name of ["pyodide.js","pyodide.asm.js","pyodide.asm.wasm","pyodide-lock.json","python_stdlib.zip"]) {
  copyFileSync("node_modules/pyodide/" + name, rt + "/" + name);
}
const modules = {};
for (const file of ["bakeslot/__init__.py", "bakeslot/models.py", "bakeslot/scheduler.py",
                    "bakeslot/batches.py", "bakeslot/parser.py", "winter.py"]) {
  modules[file] = readFileSync("../backend/" + file, "utf8");
}
// Winter Lab imports this module by name. Substitute the in-memory adapter so
// "Import kitchen bookings" can only return orders from this worker.
modules["bakeslot/schedule_handler.py"] = readFileSync("demo/schedule_handler.py","utf8");
modules["kitchen.py"] = readFileSync("demo/kitchen.py","utf8");
const source = JSON.stringify(modules);
const version = createHash("sha256").update(source).digest("hex").slice(0,16);
writeFileSync(rt + "/kitchen-" + version + ".json", source);
writeFileSync(out + "/worker.js", readFileSync("demo/worker.js","utf8").replace("__VERSION__",version));
const html = readFileSync(out + "/index.html","utf8").replace("<head>",`<head>
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; worker-src 'self'; form-action 'none'; base-uri 'none'">`);
writeFileSync(out + "/index.html",html);

// Corre Python dentro de una caja: Pyodide, en Node, que solo puede leer sus propios archivos. Sin internet, sin escribir y sin abrir programas.
import { constants } from "node:fs";
import { pathToFileURL } from "node:url";

const [, , carpeta, codigo] = process.argv;
for (const k of Object.keys(process.env)) delete process.env[k];
// Pyodide le pide a Node unos números al empezar, por una puerta que con los permisos cerrados no abre. Se le dan solo esos números.
Object.defineProperty(process, "binding", { value: () => ({ fs: constants }) });

const { loadPyodide } = await import(pathToFileURL(`${carpeta}/pyodide.mjs`).href);
const dijo = [];
const py = await loadPyodide({ indexURL: carpeta, stdout: (x) => dijo.push(x), stderr: (x) => dijo.push(x) });
let falla = 0;
try {
  const r = py.runPython(codigo);
  if (r !== undefined) dijo.push(r?.toString ? r.toString() : String(r));
} catch (e) {
  // Solo lo que sirve para corregirlo: desde la primera línea de su código.
  dijo.push(e.message.replace(/^[\s\S]*?(?=\s*File "<exec>")/, "").trim());
  falla = 1;
}
process.stdout.write(dijo.join("\n").slice(0, 8000) || "Corrió, pero no mostró nada: termina con la expresión que quieres ver, o usa print.");
process.exitCode = falla;

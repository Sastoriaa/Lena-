// El complemento de Nuclear, sin Nuclear: node pruebas/complemento.js
const { test } = require("node:test");
const assert = require("node:assert/strict");

globalThis.window = { addEventListener() {}, removeEventListener() {} };
globalThis.document = { querySelector: () => null };
Object.defineProperty(globalThis, "navigator", { value: {}, configurable: true });
const complemento = require("../nuclear-lena/index.js");

const YA = "aaaaaaaaaaa";
const ROBOT = "yt-dlp failed: ERROR: [youtube] x: Sign in to confirm you’re not a bot.";
const pista = (title, artista, segundos, mas = {}) => ({ title, artists: [{ name: artista }], durationMs: segundos && segundos * 1000, source: { provider: "youtube", id: YA }, ...mas });
const deSoundcloud = (id, title, quien, cuenta, segundos, album) => ({
  title, durationMs: segundos * 1000, album: album && { title: album }, source: { id: String(id), url: `https://soundcloud.com/${cuenta}/x${id}` },
  artists: [{ name: quien, source: { url: `https://soundcloud.com/${cuenta}` } }],
});
const deBandcamp = (id, title, quien, cuenta, album) => ({
  title, album: album && { title: album }, source: { id: String(id), url: `https://${cuenta}.bandcamp.com/track/x` }, artists: [{ name: quien, source: { url: `https://${cuenta}.bandcamp.com` } }],
});

/** El complemento puesto en un Nuclear de mentira. `suenan`: cuántos segundos trae de verdad cada una. */
function armar({ cola = [], soundcloud = [], bandcamp = [], suenan = {}, archivo, youtube = async () => { throw new Error(ROBOT); }, busqueda = async () => [] }) {
  const cuenta = { youtube: 0, soundcloud: 0, bandcamp: 0 };
  const largo = (id) => suenan[id] ?? [...soundcloud, ...bandcamp].find((t) => t.source.id === id).durationMs / 1000;
  const otros = {
    soundcloud: { searchTracks: async () => (cuenta.soundcloud++, soundcloud) },
    "soundcloud-stream": { getStreamUrl: async (id) => ({ url: `https://s/${id}`, protocol: "hls" }) },
    bandcamp: { searchTracks: async () => (cuenta.bandcamp++, bandcamp) },
    "bandcamp-stream": { getStreamUrl: async (id) => ({ url: `https://b/${id}`, protocol: "https", durationMs: largo(id) * 1000 }) },
  };
  let suyo;
  complemento.onEnable({
    Providers: { register: (p) => { suyo = p; }, get: (id) => otros[id] },
    Queue: { subscribeToCurrentItem: () => () => {}, getQueue: async () => ({ items: cola.map((track) => ({ track })) }) },
    Ytdlp: { getStream: async (url) => (cuenta.youtube++, youtube(url)), search: busqueda },
    Http: { fetch: async (url) => (url.startsWith("http://127.0.0.1:8765/") ? { text: async () => (archivo ? archivo(new URL(url).searchParams) : "Not Found") } : { text: async () => { const s = largo(url.split("/").pop()); return `#EXTM3U\n#EXTINF:${s / 2},\na\n#EXTINF:${s / 2},\nb\n`; } }) },
    Logger: { info() {}, warn() {} },
  });
  return { cuenta, poner: (id = YA) => suyo.getStreamUrlV2({ id }), buscar: suyo.searchForTrackV2 };
}

const sale = async (que, pide) => (await armar({ cola: [pide], ...que }).poner()).url;

test("pone la misma grabación, aunque el título venga adornado", async () => {
  for (const [pide, hay] of [
    [pista("Creep", "Radiohead", 239), deSoundcloud(1, "Creep", "Radiohead", "radiohead", 238)],
    [pista("HUMBLE.", "Kendrick Lamar", 177), deSoundcloud(1, "HUMBLE.", "Kendrick Lamar", "kendrick-lamar-music", 177)],
    [pista("Kendrick Lamar - HUMBLE. (Official Video)", "KendrickLamarVEVO", 177), deSoundcloud(1, "HUMBLE.", "Kendrick Lamar", "kendrick-lamar-music", 177)],
    [pista("Come Together (Remastered 2009)", "The Beatles", 259), deSoundcloud(1, "Come Together - Remastered 2009", "The Beatles", "thebeatles", 260)],
    [pista("Don't Stop", "Fleetwood Mac", 193), deSoundcloud(1, "Fleetwood Mac - Don’t Stop [Official Audio]", "Fleetwood Mac", "fleetwoodmac", 193)],
    [pista("All The Stars (with SZA)", "Kendrick Lamar, SZA", 232), deSoundcloud(1, "All The Stars", "Kendrick Lamar", "kendrick-lamar-music", 232)],
    [pista("Black Sabbath", "Black Sabbath", 380), deSoundcloud(1, "Black Sabbath - Black Sabbath", "Black Sabbath", "blacksabbath", 380)],
    [pista("Creep (Acoustic)", "Radiohead", 260), deSoundcloud(1, "Creep - Acoustic", "Radiohead", "radiohead", 260)],
    [pista("Creep", "Radiohead"), deSoundcloud(1, "Creep", "Radiohead", "radiohead", 238)],
  ]) assert.equal(await sale({ soundcloud: [hay] }, pide), "https://s/1", `${pide.title} | ${hay.title}`);
});

test("no pone covers, remixes, vivos ni lo que solo se parece", async () => {
  const creep = pista("Creep", "Radiohead", 239);
  for (const [pide, hay] of [
    [creep, deSoundcloud(1, "Creep (Radiohead Cover)", "Ana", "ana", 239)],
    [creep, deSoundcloud(1, "Creep", "Ana", "ana", 239)],
    [creep, deSoundcloud(1, "Radiohead - Creep", "Ana", "ana-canta", 239)],
    [creep, deSoundcloud(1, "Creep", "Radiohead", "ana-canta", 239)], // dice que es de ellos, pero la subió otra persona
    [creep, deSoundcloud(1, "Creep (Live at Glastonbury)", "Radiohead", "radiohead", 239)],
    [creep, deSoundcloud(1, "Creep - Acoustic", "Radiohead", "radiohead", 239)],
    [creep, deSoundcloud(1, "Creep (Very 2021 Rmx)", "Radiohead", "radiohead", 239)],
    [creep, deSoundcloud(1, "Creep (sped up)", "Radiohead", "radiohead", 239)],
    [creep, deSoundcloud(1, "Creep", "Radiohead", "radiohead", 275)],
    [creep, deSoundcloud(1, "Creep", "Radiohead", "radiohead", 239, "Live in Praha")],
    [creep, deSoundcloud(1, "Creepy", "Radiohead", "radiohead", 239)],
    [creep, deSoundcloud(1, "Radiohead type beat - Creep", "Radiohead", "radiohead", 239)],
    [creep, deSoundcloud(1, "Creep", "Radiohead Tribute", "radiohead-tribute", 239)],
    [pista("Creep (Acoustic)", "Radiohead", 260), deSoundcloud(1, "Creep", "Radiohead", "radiohead", 260)],
    [pista("Creep", "Radiohead"), deSoundcloud(1, "Creep", "Radiohead", "musica-buena", 239)],
    [pista("Old Town Road", "Lil Nas X"), deSoundcloud(1, "Old Town Road (feat. Billy Ray Cyrus)", "Lil Nas X", "lilnasx", 157)],
    [pista("Creep", "?", 239), deSoundcloud(1, "Creep", "Radiohead", "radiohead", 239)],
  ]) await assert.rejects(sale({ soundcloud: [hay] }, pide), undefined, `${pide.title} | ${hay.title}, de ${hay.artists[0].name}`);
});

test("si SoundCloud solo da 30 segundos, no sirve y mira en Bandcamp", async () => {
  const pide = pista("Sweden", "C418", 215), corta = deSoundcloud(1, "Sweden", "C418", "c418", 215);
  await assert.rejects(sale({ soundcloud: [corta], suenan: { 1: 30 } }, pide));
  assert.equal(await sale({ soundcloud: [corta], bandcamp: [deBandcamp(2, "Sweden", "C418", "c418")], suenan: { 1: 30, 2: 215 } }, pide), "https://b/2");
  await assert.rejects(sale({ bandcamp: [deBandcamp(2, "Sweden", "C418", "c418")], suenan: { 2: 190 } }, pide));
});

test("no le insiste a YouTube ni repite la búsqueda", async () => {
  const cola = [1, 2, 3, 4, 5, 6].map((n) => pista(`Tema ${n}`, "Alguien", 200, { source: { provider: "youtube", id: `aaaaaaaaaa${n}` } }));
  const n = armar({ cola });
  for (let k = 0; k < 3; k++) await assert.rejects(n.poner("aaaaaaaaaa1"));
  assert.deepEqual(n.cuenta, { youtube: 1, soundcloud: 1, bandcamp: 1 });
  for (const k of [2, 3, 4, 5, 6]) await assert.rejects(n.poner(`aaaaaaaaaa${k}`));
  assert.equal(n.cuenta.youtube, 4); // a la cuarta negada lo deja descansar
  assert.equal(n.cuenta.soundcloud, 6);
});

test("si tiene el archivo suena de ahí, sin YouTube", async () => {
  let pidio;
  const pide = pista("Come Together", "The Beatles", 259, { artists: [{ name: "The Beatles" }, { name: "Otro" }] });
  const n = armar({ cola: [pide], archivo: (q) => { pidio = q; return '{"clave": "abc", "ms": 258900}'; } }), r = await n.poner();
  assert.deepEqual([pidio.get("id"), pidio.get("titulo"), pidio.getAll("quien"), pidio.get("ms")], [YA, "Come Together", ["The Beatles", "Otro"], "259000"]);
  assert.deepEqual([r.url, r.protocol, r.durationMs, r.container], ["http://127.0.0.1:8765/mi-musica/abc", "http", 258900, undefined]);
  assert.equal(n.cuenta.youtube, 0);
  for (const archivo of [() => "{}", () => { throw new Error("cerrada"); }, () => "<html>"]) {
    const sin = armar({ cola: [pide], archivo, youtube: async () => ({ stream_url: "https://y/1", duration: 259 }) });
    assert.equal((await sin.poner()).url, "https://y/1");
  }
});

test("la que pide suelta merece un intento aunque YouTube esté descansando", async () => {
  const cola = [1, 2, 3, 4, 5, 6].map((n) => pista(`Tema ${n}`, "Alguien", 200, { source: { provider: "youtube", id: `aaaaaaaaaa${n}` } }));
  const n = armar({ cola });
  for (const k of [1, 2, 3, 4, 5]) await assert.rejects(n.poner(`aaaaaaaaaa${k}`));
  assert.equal(n.cuenta.youtube, 4);
  cola.splice(0, 5);
  await assert.rejects(n.poner("aaaaaaaaaa6"));
  assert.equal(n.cuenta.youtube, 5);
});

test("si YouTube la da, no busca en ningún otro lado", async () => {
  const n = armar({ cola: [pista("Creep", "Radiohead", 239)], youtube: async () => ({ stream_url: "https://y/1", duration: 239 }) });
  assert.equal((await n.poner()).url, "https://y/1");
  assert.deepEqual(n.cuenta, { youtube: 1, soundcloud: 0, bandcamp: 0 });
});

test("si ese video ya no está, solo acepta otro que sea la misma", async () => {
  const youtube = async (url) => { if (url.endsWith(YA)) throw new Error("Video unavailable"); return { stream_url: url, duration: 239 }; };
  const cover = { id: "bbbbbbbbbbb", title: "Creep - Radiohead (Cover)", channel: "Ana", duration: 239 }, buena = { id: "ccccccccccc", title: "Radiohead - Creep", channel: "Radiohead", duration: 238 };
  const pide = pista("Creep", "Radiohead", 239);
  assert.match(await sale({ youtube, busqueda: async () => [cover, buena] }, pide), /ccccccccccc$/);
  await assert.rejects(sale({ youtube, busqueda: async () => [cover] }, pide));
});

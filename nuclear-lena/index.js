// Complemento de Lena para Nuclear.
//
// Si la canción está en la carpeta Música, suena de ahí: se lo pregunta a Lena antes que a nadie.
// Lena ya sabe cuál es la grabación: viene en la fuente de la canción. El complemento de YouTube no la mira y vuelve a buscar, que tarda
// el triple y a veces encuentra un vivo o un cover. Este la usa tal cual, y solo busca cuando no viene o cuando falla.
// Si YouTube no la da, busca esa misma grabación en SoundCloud y en Bandcamp, con los complementos de Nuclear. Si no está, no pone otra.
// Además le cuenta a Windows qué suena, que Nuclear no lo logra: sin esto no servirían las teclas multimedia ni sabría nadie qué canción es.
// Y corrige que al cambiar de canción se oiga un segundo de la anterior.

const YO = "lena";
const VIDEO = /^[\w-]{11}$/;
const DESPACIO = /not a bot|HTTP Error 429|Too Many Requests/i; // YouTube dice que son muchos pedidos: no se le insiste
const OTRA_VEZ = 2 * 60e3;   // a los cuánto se le vuelve a pedir la misma
const SEGUIDAS = 4;          // cuántas negadas para dejarlo descansar del todo
const DESCANSOS = [2, 5, 10, 20, 30].map((m) => m * 60e3); // cada vez más. Lena vuelve a probar con estos mismos
const EN_ARCHIVO = "http://127.0.0.1:8765/mi-musica"; // lo contesta Lena
const PACIENCIA = 3000;      // ms que se le espera
const CERCA = 3000;          // ms que pueden distar dos copias de una grabación
const LUGARES = [["soundcloud", "soundcloud-stream"], ["bandcamp", "bandcamp-stream"]]; // [quien busca, quien da el sonido]
const OTRA_VERSION = /\b(?:acoustic|acustic[ao]|live|en vivo|concert|concierto|remix|karaoke|cover|instrumental|sped up|slowed|nightcore|tribute|8d|lofi|reaction|reaccion)\b/g;

const llano = (t) => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const palabras = (t) => llano(t).match(/[\p{L}\p{N}]+/gu) || [];
const cuantas = (pedidas, hay) => (pedidas.length ? pedidas.filter((p) => hay.has(p)).length / pedidas.length : 0);
const suya = (pista) => (pista?.source?.provider === "youtube" && VIDEO.test(pista.source.id) ? pista.source.id : "");

/** De lo que encontró, primero lo que más se parece: título, artista y duración, y sin ser otra versión que nadie pidió. */
function ordenar(pista, halladas) {
  const titulo = palabras(pista.title.replace(/[([].*?[)\]]/g, ""));
  const quien = palabras(pista.artists?.[0]?.name);
  const pedidas = new Set(llano(pista.title).match(OTRA_VERSION) || []);
  const nota = (h) => {
    const hay = new Set(palabras(`${h.title} ${h.channel || ""}`));
    const ajena = (llano(h.title).match(OTRA_VERSION) || []).some((v) => !pedidas.has(v));
    const lejos = pista.durationMs && h.duration ? Math.min(Math.abs(pista.durationMs / 1000 - h.duration) / 30, 1) : 0;
    return 2 * cuantas(titulo, hay) + cuantas(quien, hay) - (ajena ? 1 : 0) - lejos;
  };
  return halladas.map((h) => [nota(h), h]).sort((a, b) => b[0] - a[0]).map(([, h]) => h);
}

// ---------- Si es la misma grabación ----------

const ADORNO = new RegExp("^(?:(?:(?:official|oficial|music|lyrics?|letra|con|audio|video|videoclip|visuali[sz]er|hd|hq|4k|explicit|bonus|track)(?: |$))+|original mix|album version" +
  "|(?:\\d{4} )?(?:digital(?:ly)? )?remaster(?:ed|izad[oa])?(?: \\d{4})?(?: version)?)$");
const enFila = (t) => palabras((t || "").replace(/['’`´]/g, "").replace(/&/g, " and ")).map((p) => (p === "pt" ? "part" : p));
/** «The Beatles - Topic», «KendrickLamarVEVO»: el nombre pelado. */
const pelado = (nombre) => {
  const junto = enFila(nombre).join("").replace(/^the(?=.)/, "");
  return junto.replace(/(?:vevo|topic|official|oficial|musica|music|band|banda|tv)+$/, "") || junto;
};
const nombres = (n) => [n, ...(n || "").split(/\s*(?:,|;|\/|&|\bfeat\b\.?|\bft\b\.?|\sx\s|\sy\s)\s*/i)].filter(Boolean);

/** Un título, sin lo que no cambia la grabación: {que: lo que queda, con: los invitados que nombra}. */
function partir(titulo, quienes) {
  const con = [], partes = [];
  const suelto = (titulo || "").replace(/[([]([^)\]]*)[)\]]/g, (_, dentro) => (partes.push(dentro), " "))
    .replace(/\s(?:official|oficial)\s+(?:(?:music|lyrics?|hd|4k)\s+)?(?:video|audio)\s*$/i, "")
    .replace(/\bprod(?:\.|uced)? (?:by )?.*$/i, "")
    .replace(/\b(?:feat|ft|featuring)\b\.?(.*)$/i, (_, quien) => (con.push(...enFila(quien)), " "));
  const quedan = [...suelto.split(/\s+[-–—|·]+\s+|\s*\|\s*/), ...partes].flatMap((parte) => {
    const p = enFila(parte);
    if (/^(?:feat|ft|featuring|with|con|w)$/.test(p[0]) && partes.includes(parte)) return con.push(...p.slice(1)), [];
    return !p.length || /^prod/.test(p[0]) || ADORNO.test(p.join(" ")) ? [] : [p.join(" ")];
  });
  const suyas = new Set(quienes.flatMap(enFila)), pelados = new Set(quienes.map(pelado));
  const deQuien = (p) => pelados.has(pelado(p)) || p.split(" ").every((x) => suyas.has(x) || /^(?:and|x|y|vevo)$/.test(x));
  const sin = quedan.filter((p) => !deQuien(p));
  return { que: (sin.length ? sin : quedan.slice(0, 1)).join(" "), con: con.filter((x) => !suyas.has(x) && !/^(?:and|x|y)$/.test(x)) };
}

/** Si lo hallado, {titulo, cuenta, album, ms}, es la grabación que pidió. Ante la duda, no: prefiere que no suene a que suene otra.
 *  Tiene que haberla subido el propio artista: en el nombre cualquiera escribe «Radiohead», y es un cover. */
function misma(pista, h) {
  const quienes = (pista.artists || []).flatMap((a) => nombres(a.name)).filter((n) => pelado(n));
  const suyo = (n) => Boolean(n) && quienes.some((q) => pelado(q) === pelado(n));
  const pedida = partir(pista.title, quienes), hay = partir(h.titulo, quienes);
  if (!suyo(h.cuenta) || !pedida.que || pedida.que !== hay.que) return false;
  const rara = llano(h.album).match(OTRA_VERSION);
  if (rara && !rara.some((v) => llano(`${pista.title} ${pista.album?.title || ""}`).includes(v))) return false;
  if (pista.durationMs && h.ms) return Math.abs(pista.durationMs - h.ms) <= CERCA;
  return [...pedida.con].sort().join() === [...hay.con].sort().join(); // sin saber cuánto dura, con los mismos invitados
}

// ---------- De dónde sale el sonido ----------

const grabacion = (id, title, segundos, foto) => ({
  id, title, failed: false, durationMs: segundos ? segundos * 1000 : undefined, thumbnail: foto || undefined, source: { provider: YO, id },
});

/** De SoundCloud o Bandcamp: quién la subió va en la dirección. */
const ficha = (t) => {
  const url = new URL(t.artists?.[0]?.source?.url || t.source.url), [antes] = url.hostname.split(".");
  return { titulo: t.title, album: t.album?.title, ms: t.durationMs, cuenta: antes === "soundcloud" || antes === "www" ? url.pathname.split("/")[1] : antes };
};

/** Cuánto suena de verdad: de muchas, SoundCloud solo da 30 segundos. */
async function dura(api, sonido) {
  if (sonido.protocol !== "hls") return sonido.durationMs || 0;
  const lista = await (await api.Http.fetch(sonido.url)).text();
  return [...lista.matchAll(/#EXTINF:([\d.]+)/g)].reduce((n, [, s]) => n + Number(s) * 1000, 0);
}

/** {lugar, id, sonido} de esa misma grabación, o nada si no está. */
async function enOtroLado(api, pista) {
  let fallo;
  const que = `${nombres(pista.artists?.[0]?.name)[1] || ""} ${pista.title.replace(/[([].*?[)\]]/g, (x) => (llano(x).match(OTRA_VERSION) ? x : ""))}`.trim();
  for (const [fichas, sonidos] of LUGARES) {
    const busca = api.Providers.get(fichas, "metadata"), da = api.Providers.get(sonidos, "streaming");
    if (!busca || !da) continue;
    try {
      for (const t of (await busca.searchTracks({ query: que, limit: 15 })).filter((x) => misma(pista, ficha(x))).slice(0, 3)) {
        try {
          const sonido = await da.getStreamUrl(t.source.id), ms = await dura(api, sonido), debe = pista.durationMs || t.durationMs;
          if (ms && (!debe || Math.abs(ms - debe) <= CERCA)) return { lugar: sonidos, id: t.source.id, sonido };
        } catch { /* esa no la deja oír: la siguiente */ }
      }
    } catch (error) {
      fallo = error;
    }
  }
  if (fallo) throw fallo;
}

function proveedor(api) {
  const pedidas = new Map(); // de cada grabación exacta, la canción: por si falla y hay que buscar otra

  const buscar = async (pista) =>
    ordenar(pista, await api.Ytdlp.search(`${pista.artists?.[0]?.name || ""} ${pista.title}`.trim(), 8))
      .map((h) => grabacion(h.id, h.title, h.duration, h.thumbnail));

  const sonido = async (id) => {
    const r = await api.Ytdlp.getStream(`https://www.youtube.com/watch?v=${id}`);
    return {
      url: r.stream_url, protocol: "https", durationMs: r.duration ? r.duration * 1000 : undefined,
      container: r.container || undefined, codec: r.codec || undefined, source: { provider: YO, id },
    };
  };

  const negadas = new Map(); // id: hasta cuándo no se le pide otra vez a YouTube
  let hasta = 0, van = 0;
  const deYouTube = async (id) => {
    // En el descanso solo pasa la que pidió suelta: esa merece un intento.
    if (Date.now() < (negadas.get(id) || 0) || Date.now() < hasta && (await api.Queue.getQueue()).items.length > 1) throw new Error("Too Many Requests: a YouTube se le pide más tarde");
    try {
      const r = await sonido(id);
      van = hasta = 0;
      return r;
    } catch (error) {
      if (DESPACIO.test(String(error))) {
        negadas.set(id, Date.now() + OTRA_VEZ);
        if (++van >= SEGUIDAS) hasta = Date.now() + DESCANSOS[Math.min(van - SEGUIDAS, DESCANSOS.length - 1)]; // tras el descanso, con una que niegue basta
      }
      throw error;
    }
  };

  const laPista = async (id) => pedidas.get(id) ||
    (await api.Queue.getQueue()).items.map((i) => i.track).find((t) => t.source?.id === id || t.streamCandidates?.some((g) => g.id === id));

  /** El archivo que tiene de esa canción, si tiene. Sin decir en qué formato viene: Nuclear lo toca entero, como a cualquier audio. */
  const deSuCarpeta = async (id) => {
    try {
      const pista = await laPista(id);
      if (!pista) return;
      const pide = new URLSearchParams([["id", id], ["titulo", pista.title], ["ms", pista.durationMs || 0], ...(pista.artists || []).map((a) => ["quien", a.name])]);
      const tarde = new Promise((_, no) => setTimeout(() => no(new Error("Lena no contestó")), PACIENCIA));
      const r = await Promise.race([api.Http.fetch(`${EN_ARCHIVO}?${pide}`).then((x) => x.text()).then(JSON.parse), tarde]);
      if (r.clave) return { url: `${EN_ARCHIVO}/${r.clave}`, protocol: "http", durationMs: r.ms, source: { provider: YO, id } };
    } catch { /* Lena está cerrada: como si no la tuviera */ }
  };

  const repuestos = new Map(); // id: {lugar, id} de la misma en otro lado, o null si no está
  const conRepuesto = async (id) => {
    const suya = await deSuCarpeta(id);
    if (suya) return suya;
    try {
      return await deYouTube(id);
    } catch (error) {
      const pista = await laPista(id), otra = repuestos.get(id);
      if (!pista || otra === null) throw error;
      if (otra) return api.Providers.get(otra.lugar, "streaming").getStreamUrl(otra.id);
      if (!DESPACIO.test(String(error))) { // ese video ya no está: la misma puede estar en otro
        const halladas = await api.Ytdlp.search(`${pista.artists?.[0]?.name || ""} ${pista.title}`.trim(), 8).catch(() => []);
        const h = halladas.find((x) => x.id !== id && misma(pista, { titulo: x.title, cuenta: x.channel, ms: x.duration * 1000 }));
        const r = h && await deYouTube(h.id).catch(() => null);
        if (r) return r;
      }
      let hallada;
      try {
        hallada = await enOtroLado(api, pista);
      } catch (fallo) {
        api.Logger.warn(`No pude buscarla en otro lado: ${String(fallo).slice(0, 160)}`);
        throw error;
      }
      if (repuestos.size > 500) repuestos.clear();
      repuestos.set(id, hallada ? { lugar: hallada.lugar, id: hallada.id } : null);
      if (!hallada) {
        api.Logger.warn("YouTube no la dio, y la misma grabación no está en otro lado");
        throw error;
      }
      api.Logger.info(`YouTube no la dio: la misma grabación sale de ${hallada.lugar}`);
      return hallada.sonido;
    }
  };

  return {
    id: YO, kind: "streaming", name: "Lena",
    searchForTrack: (artist, title) => buscar({ title, artists: [{ name: artist }] }),
    searchForTrackV2: async (pista) => {
      const id = suya(pista);
      if (!id) return buscar(pista);
      pedidas.set(id, pista);
      if (pedidas.size > 500) pedidas.delete(pedidas.keys().next().value);
      return [grabacion(id, pista.title, (pista.durationMs || 0) / 1000)];
    },
    getStreamUrl: conRepuesto,
    getStreamUrlV2: (g) => conRepuesto(g.id),
  };
}

/** Al pasar de canción, Nuclear devuelve la anterior al comienzo. Cuando ese aviso de «ya se puede oír» llega, él ya mandó a sonar la nueva, que todavía
 *  no ha cargado, así que suena la anterior. Aquí se detienen los avisos de la que ya pasó. */
function sinLaAnterior(api) {
  let pasada = "";
  const frenar = (e) => {
    if (pasada && e.target.src === pasada) e.stopImmediatePropagation();
  };
  window.addEventListener("canplay", frenar, true);
  const dejar = api.Queue.subscribeToCurrentItem(() => { pasada = document.querySelector("audio")?.src || ""; });
  return () => {
    window.removeEventListener("canplay", frenar, true);
    dejar();
  };
}

let soltar = [];

module.exports = {
  onEnable(api) {
    api.Providers.register(proveedor(api));
    soltar = [sinLaAnterior(api)];
    const controles = navigator.mediaSession;
    if (!controles) return;
    const contar = async (pista) => {
      if (!pista) return;
      controles.metadata = new MediaMetadata({
        title: pista.title, artist: (pista.artists || []).map((a) => a.name).join(", "), album: pista.album?.title || pista.title,
        artwork: (pista.artwork?.items || []).slice(0, 1).map((i) => ({ src: i.url })),
      });
    };
    const manejar = {
      play: () => api.Playback.play(), pause: () => api.Playback.pause(),
      nexttrack: () => api.Queue.goToNext(), previoustrack: () => api.Queue.goToPrevious(),
    };
    for (const [orden, hacer] of Object.entries(manejar)) controles.setActionHandler(orden, () => void hacer());
    soltar.push(
      api.Events.on("trackStarted", contar),
      api.Events.on("playbackResumed", async () => contar((await api.Queue.getCurrentItem())?.track)),
      () => Object.keys(manejar).forEach((orden) => controles.setActionHandler(orden, null)),
    );
  },
  onDisable(api) {
    api.Providers.unregister(YO);
    soltar.forEach((f) => f());
    soltar = [];
  },
};

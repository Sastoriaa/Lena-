// Complemento de Lena para Nuclear.
//
// Lena ya sabe cuál es la grabación: viene en la fuente de la canción. El complemento de YouTube no la mira y vuelve a buscar, que tarda
// el triple y a veces encuentra un vivo o un cover. Este la usa tal cual, y solo busca cuando no viene o cuando falla.
// Además le cuenta a Windows qué suena, que Nuclear no lo logra: sin esto no servirían las teclas multimedia ni sabría nadie qué canción es.

const YO = "lena";
const VIDEO = /^[\w-]{11}$/;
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

const grabacion = (id, title, segundos, foto) => ({
  id, title, failed: false, durationMs: segundos ? segundos * 1000 : undefined, thumbnail: foto || undefined, source: { provider: YO, id },
});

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

  const conRepuesto = async (id) => {
    try {
      return await sonido(id);
    } catch (error) {
      const pista = pedidas.get(id);
      if (!pista) throw error;
      api.Logger.warn(`La grabación exacta no sonó; busco otra: ${String(error).slice(0, 160)}`);
      for (const otra of (await buscar(pista)).filter((g) => g.id !== id).slice(0, 2)) {
        try {
          return await sonido(otra.id);
        } catch { /* la siguiente */ }
      }
      throw error;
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

let soltar = [];

module.exports = {
  onEnable(api) {
    api.Providers.register(proveedor(api));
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
    soltar = [
      api.Events.on("trackStarted", contar),
      api.Events.on("playbackResumed", async () => contar((await api.Queue.getCurrentItem())?.track)),
      () => Object.keys(manejar).forEach((orden) => controles.setActionHandler(orden, null)),
    ];
  },
  onDisable(api) {
    api.Providers.unregister(YO);
    soltar.forEach((f) => f());
    soltar = [];
  },
};

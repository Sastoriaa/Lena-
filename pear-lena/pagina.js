// Lo que Lena sabe hacer dentro de Pear. Las órdenes se llaman como en Nuclear, así que para ella los dos son iguales.
(() => {
  const $ = (q) => document.querySelector(q);
  const cola = () => $("#queue"), almacen = () => cola().queue.store.store, q = () => almacen().getState().queue, api = () => $("#movie_player");
  const pinta = (type, payload) => cola().dispatch({ type, payload });
  const suyo = (i) => i.playlistPanelVideoRenderer || i.playlistPanelVideoWrapperRenderer?.primaryRenderer?.playlistPanelVideoRenderer || {};
  const items = () => q().items, va = () => Math.max(0, q().selectedItemIndex ?? 0);
  const dicha = new Map(); // la canción como la dijo Lena, por su número
  let numero = 0, cambio = null, callar = false, quieta = false, arranque = 0, orden = 0, revuelta = false;

  const texto = (t) => (t?.runs || []).map((r) => r.text).join("");
  const segundos = (t) => t.split(":").reduce((a, n) => a * 60 + (+n || 0), 0);
  const nombre = (i) => { const v = suyo(i); return v.lenaId ??= `n${++numero}`; };
  function pista(i) {
    const v = suyo(i), hay = dicha.get(v.lenaId);
    if (hay) return hay;
    const runs = v.longBylineText?.runs || [];
    const quienes = runs.filter((r) => /ARTIST|USER_CHANNEL/.test(r.navigationEndpoint?.browseEndpoint?.browseEndpointContextSupportedConfigs?.browseEndpointContextMusicConfig?.pageType || ""));
    const fuente = { provider: "youtube", id: v.videoId };
    return {
      title: texto(v.title), artists: (quienes.length ? quienes : runs.slice(0, 1)).map((r) => ({ name: r.text, roles: ["main"] })), source: fuente,
      durationMs: segundos(texto(v.lengthText)) * 1000, artwork: { items: [{ url: v.thumbnail?.thumbnails?.at(-1)?.url || "", purpose: "cover" }] },
    };
  }
  const fallo = () => { const p = api().getPlayerResponse?.()?.playabilityStatus?.status; return !!p && p !== "OK"; };
  // Mientras la página cambia de canción sigue contestando por la anterior.
  function cambiando() {
    if (cambio && (api().getVideoData()?.video_id !== cambio.antes || Date.now() - cambio.cuando > 20000)) cambio = null;
    return !!cambio;
  }
  const enseñar = (i, n) => i && { id: nombre(i), track: pista(i), status: n !== va() ? "idle" : cambiando() ? "loading" : fallo() ? "error" : !quieta && [-1, 3].includes(api().getPlayerState()) ? "loading" : "success" };
  const donde = (id) => { const n = items().findIndex((i) => nombre(i) === id); if (n < 0) throw new Error("esa ya no está en la cola"); return n; };

  function ir(n) {
    if (n < 0 || n >= items().length) return false;
    const antes = api().getVideoData()?.video_id;
    if (n === va() && suyo(items()[n]).videoId === antes) api().seekTo(0);
    else { if (suyo(items()[n]).videoId !== antes) cambio = { antes, cuando: Date.now() }; parar(); pinta("SET_INDEX", n); }
    return true;
  }
  // Tras una pausa la página deja la nueva quieta: se le insiste hasta que suene.
  function sonar() {
    clearInterval(arranque);
    const hasta = Date.now() + 25000, probar = () => {
      if (Date.now() > hasta || !items().length || fallo() && !cambiando()) return clearInterval(arranque);
      if (cambiando()) return;
      const e = api().getPlayerState();
      if (e === 1) clearInterval(arranque);
      else if (e !== 3) api().playVideo();
    };
    arranque = setInterval(probar, 1000);
    probar();
  }
  const parar = () => { if ([1, 3].includes(api().getPlayerState())) api().pauseVideo(); }; // pausado sin nada puesto, la primera tarda 15 segundos
  const pausar = () => { clearInterval(arranque); parar(); };
  const pedir = (camino, cuerpo) => $("ytmusic-app").networkManager.fetch(camino, cuerpo);
  async function buscar(videoIds) {
    try {
      return ((await pedir("/music/get_queue", { videoIds })).queueDatas || []).map((x) => x.content).filter(Boolean);
    } catch (e) { // con una sola que ya no exista, YouTube niega todo el grupo: se parte hasta apartarla
      if (![400, 404, 500].includes(e?.error?.code)) throw e;
      if (videoIds.length === 1) return [];
      const medio = videoIds.length >> 1;
      return [...await buscar(videoIds.slice(0, medio)), ...await buscar(videoIds.slice(medio))];
    }
  }
  async function meter(tracks, donde) {
    const vacia = !items().length;
    let n = donde ?? items().length;
    for (let d = 0; d < tracks.length; d += 50) {
      const grupo = tracks.slice(d, d + 50), hallados = await buscar(grupo.map((t) => t.source.id));
      let g = 0;
      for (const i of hallados) { // las que YouTube ya no tiene no vuelven, así que se casan en orden
        while (g < grupo.length && grupo[g].source.id !== suyo(i).videoId) g++;
        if (g < grupo.length) dicha.set(nombre(i), grupo[g++]);
        else { nombre(i); g = 0; }
      }
      if (!hallados.length) continue;
      const primera = vacia && !items().length, antes = api().getVideoData()?.video_id;
      pinta("ADD_ITEMS", { nextQueueItemId: q().nextQueueItemId, index: n, items: hallados, shuffleEnabled: false, shouldAssignIds: true });
      n += hallados.length;
      if (primera) { if (suyo(hallados[0]).videoId !== antes) cambio = { antes, cuando: Date.now() }; pinta("SET_INDEX", 0); }
    }
    if (!items().length) throw new Error("YouTube no tiene esas canciones");
  }
  function quitar(n) {
    const iba = va();
    if (n === iba && n < items().length - 1) ir(n + 1);
    pinta("REMOVE_ITEM", n);
    if (n <= iba && va() && !(n === iba && va() === n)) pinta("SET_INDEX", n === iba ? n : iba - 1); // la página no corre la cuenta
  }
  const mover = (de, a) => de !== a && pinta("MOVE_ITEM", { fromIndex: de, toIndex: a });
  const REPETIR = { off: "NONE", one: "ONE", all: "ALL" };
  // Mover cada una cuesta 50 ms: las próximas van ya, y las demás de a poco, por si pasan de canción o quitan alguna mientras.
  async function ordenar(quiere) {
    const este = ++orden;
    let previa = null, hechas = 0;
    for (const id of quiere) {
      if (este !== orden) return;
      const hay = items().map(nombre), de = hay.indexOf(id);
      if (de <= va()) continue;
      const a = Math.max(va(), hay.indexOf(previa)) + 1;
      if (de !== a) mover(de, de < a ? a - 1 : a);
      previa = id;
      if (++hechas > 10) await new Promise((r) => setTimeout(r, 60));
    }
  }

  document.addEventListener("playing", (e) => { if (callar && e.target.tagName === "VIDEO") { callar = false; e.target.pause(); } }, true);

  const SABE = {
    "Queue.getQueue": () => ({ items: items().map(enseñar), currentIndex: va() }),
    "Queue.getCurrentItem": () => enseñar(items()[va()], va()) || null,
    "Queue.clearQueue": () => { pausar(); orden++; pinta("CLEAR"); dicha.clear(); revuelta = false; cambio = null; },
    "Queue.addToQueue": ({ tracks }) => meter(tracks),
    "Queue.addNext": ({ tracks }) => meter(tracks, items().length ? va() + 1 : 0),
    "Queue.addAt": ({ tracks, index }) => meter(tracks, index),
    "Queue.removeByIds": ({ ids }) => { for (const id of ids) quitar(donde(id)); },
    "Queue.goToId": ({ id }) => ir(donde(id)),
    "Queue.goToIndex": ({ index }) => ir(index),
    "Queue.goToNext": () => ir(va() + 1) || (q().repeatMode === "ALL" && ir(0)),
    "Queue.goToPrevious": () => ir(va() - 1) || ir(0),
    "Queue.move": ({ id, index }) => mover(donde(id), index),
    "Playback.play": () => { callar = quieta = false; sonar(); },
    "Playback.pause": () => { callar = cambiando(); pausar(); },
    "Playback.callada": () => { callar = quieta = true; pausar(); },
    "Playback.seekTo": ({ seconds }) => api().seekTo(seconds, true),
    "Playback.getState": () => {
      const e = api().getPlayerState(), espera = cambiando();
      return { status: espera ? "stopped" : e === 1 ? "playing" : e === 2 || quieta ? "paused" : "stopped", seek: espera ? 0 : api().getCurrentTime(), duration: espera ? 0 : api().getDuration() };
    },
    "Playback.setRepeatMode": ({ mode }) => { for (let n = 0; n < 3 && q().repeatMode !== REPETIR[mode]; n++) $("ytmusic-player-bar").onRepeatButtonClick(); return q().repeatMode; },
    "Playback.getRepeatMode": () => Object.keys(REPETIR).find((k) => REPETIR[k] === q().repeatMode) || "off",
    // Propio: el de la página no se puede deshacer. Revuelve lo que falta, y al quitarlo vuelve al orden en que entraron.
    "Playback.setShuffleEnabled": ({ enabled }) => {
      if (enabled === revuelta) return;
      revuelta = enabled;
      const quiere = items().slice(va() + 1).map(nombre);
      if (enabled) for (let n = quiere.length - 1; n > 0; n--) { const m = Math.floor(Math.random() * (n + 1)); [quiere[n], quiere[m]] = [quiere[m], quiere[n]]; }
      else quiere.sort((a, b) => a.slice(1) - b.slice(1));
      ordenar(quiere);
    },
    "Volumen.poner": ({ de }) => { api().unMute?.(); api().setVolume(de); $("ytmusic-player-bar").updateVolume?.(de); },
    "Volumen.ver": () => api().getVolume(),
    "Cuenta.hay": () => !!window.ytcfg?.get("LOGGED_IN"),
    "Cuenta.pedir": ({ camino, cuerpo }) => pedir(camino, cuerpo),
    "Pagina.ir": ({ a }) => $("ytmusic-app").navigate(a),
    "Pagina.letra": async () => {
      if (!$("ytmusic-app-layout")?.hasAttribute("player-page-open")) $(".toggle-player-page-button")?.click();
      await new Promise((r) => setTimeout(r, 600));
      document.querySelectorAll("ytmusic-player-page tp-yt-paper-tab")[1]?.click();
    },
  };
  window.__lena = async (orden, datos) => {
    if (!Object.hasOwn(SABE, orden)) throw new Error(`no conozco ${orden}`);
    try {
      return (await SABE[orden](datos)) ?? null;
    } catch (e) { // la página lanza objetos, que por la puerta no pasan
      throw e instanceof Error ? e : new Error(`YouTube: ${e?.error?.status || "no contestó"}`);
    }
  };
  window.__lena.sabe = Object.keys(SABE);
})();

// Corre dentro de YouTube Music, en el Zen de Lena. Le dice qué suena, cambia de canción sin volver a cargar la página, y hace los
// pedidos de ella (me gusta, listas, historial) con la sesión que la página ya tiene abierta. No lee contraseñas ni cookies.
const pagina = window.wrappedJSObject;
const app = () => pagina.document.querySelector("ytmusic-app");
const reproductor = () => pagina.document.getElementById("movie_player");
const contar = (algo) => browser.runtime.sendMessage(algo).catch(() => {});

contar({ cuenta: [...document.scripts].some((s) => /"LOGGED_IN":\s*true/.test(s.textContent)) });

function pista() {
  const d = reproductor()?.getVideoData?.();
  return { id: d?.video_id || "", titulo: d?.title || "", artista: d?.author || "" };
}
for (const que of ["playing", "pause"]) document.addEventListener(que, () => contar({ pista: { ...pista(), suena: que === "playing" } }), true);

async function cambiar(url) {
  const q = new URL(url).searchParams, id = q.get("v"), lista = q.get("list");
  if (!id || !app()?.networkManager) return false;
  const watchEndpoint = { videoId: id, ...(lista && { playlistId: lista }) };
  const aviso = cloneInto({ detail: { endpoint: { watchEndpoint } }, bubbles: true, composed: true }, pagina);
  app().dispatchEvent(new pagina.CustomEvent("yt-navigate", aviso));
  for (let i = 0; i < 30; i++) {
    await new Promise((sigue) => setTimeout(sigue, 100));
    if (pista().id === id) {
      if (document.querySelector("video")?.paused) reproductor().playVideo?.();
      else if (i === 0) contar({ pista: { ...pista(), suena: true } }); // ya era la que sonaba
      return true;
    }
  }
  return false;
}

function pedir(ruta, cuerpo) {
  if (!app()?.networkManager?.fetch) return { espera: true };
  return new Promise((listo) => {
    const bien = (r) => listo({ datos: pagina.JSON.stringify(r) });
    const mal = (e) => listo({ error: String(e?.message ?? e).slice(0, 200) });
    app().networkManager.fetch(ruta, cloneInto(cuerpo, pagina)).then(exportFunction(bien, pagina), exportFunction(mal, pagina));
  });
}

browser.runtime.onMessage.addListener((m) => (m.orden === "poner" ? cambiar(m.url) : Promise.resolve(pedir(m.ruta, m.cuerpo))));

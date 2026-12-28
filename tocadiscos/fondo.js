// Recibe de Lena qué poner y lo abre siempre en la misma pestaña. Solo habla con ella, dentro de este PC.
const PUERTO = 8765; // lo cambia tocadiscos.py al armar la extensión
const SIN_LENA = 20; // segundos: si ella se cerró, esto se cierra también
let canal, solo;

const contar = (algo) => canal?.readyState === 1 && canal.send(JSON.stringify(algo));

async function cerrar() {
  for (const v of await browser.windows.getAll()) browser.windows.remove(v.id);
}

const enLaPagina = async (m) => {
  const [p] = await browser.tabs.query({ url: "https://music.youtube.com/*" });
  return p && browser.tabs.sendMessage(p.id, m).catch(() => null); // todavía no ha cargado
};

async function poner(url) {
  if (await enLaPagina({ orden: "poner", url })) return;
  const [primera, ...otras] = await browser.tabs.query({});
  if (primera) await browser.tabs.update(primera.id, { url, active: true });
  else await browser.tabs.create({ url });
  browser.tabs.remove(otras.map((p) => p.id));
}

function conectar() {
  canal = new WebSocket(`ws://127.0.0.1:${PUERTO}/tocadiscos`);
  canal.onopen = async () => {
    clearTimeout(solo);
    solo = null;
    contar({ suena: (await browser.tabs.query({ audible: true })).length > 0 });
  };
  canal.onmessage = ({ data }) => {
    const { orden, url, n, ruta, cuerpo } = JSON.parse(data);
    if (orden === "poner" && url.startsWith("https://music.youtube.com/")) poner(url);
    else if (orden === "pedir") enLaPagina({ orden, ruta, cuerpo }).then((r) => contar({ respuesta: n, ...(r || { espera: true }) }));
    else if (orden === "cerrar") cerrar();
  };
  canal.onclose = () => {
    solo ??= setTimeout(cerrar, SIN_LENA * 1000);
    setTimeout(conectar, 1000);
  };
}

browser.tabs.onUpdated.addListener((_id, { audible }) => { if (audible !== undefined) contar({ suena: audible }); });
browser.runtime.onMessage.addListener(contar);
conectar();

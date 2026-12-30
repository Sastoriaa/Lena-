# Programas que Lena sabe usar

Cada archivo `.json` de esta carpeta le enseña un programa. Ninguno viene incluido: se bajan de su página y conservan su licencia. Si falta, Lena simplemente no lo ofrece, y al instalarlo aparece solo, sin actualizarla.

Los que no tienen instalador se descomprimen en `%USERPROFILE%\.lena\programas\<nombre>`. La ruta exacta que busca cada uno está en su campo `necesita`.

## Estudio y medicina

| Programa | Para qué lo usa | Licencia |
|---|---|---|
| [Z-Anatomy](https://www.z-anatomy.com) | El atlas del cuerpo en 3D. `atlas/exportar.py` prepara los datos | CC BY-SA |
| [Human muscle rig](https://github.com/Robin38n/human-muscle-rig) | Ver los músculos en movimiento, en su página | MIT |
| [3D Slicer](https://www.slicer.org) | Tomografías y resonancias de casos públicos | Tipo BSD |
| [Zotero](https://www.zotero.org) | Bibliografía y citas | AGPL 3 |
| [PDFMathTranslate](https://github.com/PDFMathTranslate/PDFMathTranslate) | Traducir artículos sin perder el diseño | AGPL 3 |
| [Obsidian](https://obsidian.md) | Escribir en tus notas | Gratis, no es de código abierto |
| [Mermaid](https://github.com/mermaid-js/mermaid) | Algoritmos de manejo y esquemas | MIT |
| [Pyodide](https://github.com/pyodide/pyodide), con [Node](https://nodejs.org) | Cuentas exactas en una caja cerrada | MPL 2, MIT |

## Archivos y documentos

| Programa | Para qué lo usa | Licencia |
|---|---|---|
| [Paperbat](https://github.com/TargetZero1/paperbat) | Unir, cortar y leer PDF | MIT |
| [Filee](https://github.com/KnifeLemon/Filee) | Pasar de un formato a otro | MIT |
| [GenOffice](https://github.com/genspark-ai/genoffice) | Word, Excel y PowerPoint | Apache 2.0 |
| [rclip](https://github.com/yurijmikhalevich/rclip) | Encontrar fotos por lo que muestran | MIT |
| [Kensaku](https://github.com/yjid/kensaku) | Buscar dentro de tus documentos | MIT |
| [Arke](https://github.com/Koimsurai/Arke) | Explorador de archivos | AGPL 3 |
| [Kopia](https://github.com/kopia/kopia) | Copias de seguridad cifradas | Apache 2.0 |

## Video, música y audio

| Programa | Para qué lo usa | Licencia |
|---|---|---|
| [FFmpeg](https://ffmpeg.org) y [ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) | Cortar, subtitular y convertir video | GPL 3, MIT |
| [Concat](https://github.com/jub0t/Concat) | Editor de video, con el proyecto ya armado | AGPL 3 |
| [HyperFrames](https://github.com/heygen-com/hyperframes) | Animaciones y videos con letras | Apache 2.0 |
| [OBS Studio](https://github.com/obsproject/obs-studio) | Grabar, cambiar de escena y transmitir | GPL 2 |
| [mpv](https://github.com/mpv-player/mpv) | Películas | GPL 2 o posterior |
| [Subliminal](https://github.com/Diaoul/subliminal) y [ffsubsync](https://github.com/smacke/ffsubsync) | Buscar subtítulos y cuadrarlos | MIT |
| [LiveCaptions Translator](https://github.com/SakiRinn/LiveCaptions-Translator) | Traducir en vivo lo que suena | Apache 2.0 |
| [Pear Desktop](https://github.com/pear-devs/pear-desktop) | Donde suena la música, con su cuenta. Los cambios que se le hicieron están en `pear-lena/` | MIT |
| [Nuclear](https://github.com/NuclearPlayer/nuclear) | Donde suena la música si no está Pear. Su complemento está en `nuclear-lena/` | AGPL 3 |

`audiolibros` usa FFmpeg y la voz de Lena, sin otro programa. `estudio` junta lo que ya hay: resume con Claude, graba con `audiolibros` y traduce con PDFMathTranslate si está instalado.

## El PC y el celular

| Programa | Para qué lo usa | Licencia |
|---|---|---|
| [agent-browser](https://github.com/vercel-labs/agent-browser), con [Zen](https://zen-browser.app) | Usar páginas en un navegador aparte, sin ventana | Apache 2.0, MPL 2 |
| [agent-desktop](https://github.com/vercel-labs/agent-desktop) | Manejar un programa abierto sin traerlo al frente | Apache 2.0 |
| [ActivityWatch](https://github.com/ActivityWatch/activitywatch) | Saber en qué se te va el tiempo | MPL 2 |
| [Norbanner](https://github.com/NobodyNot543/Norbanner) | La barra, el menú y el escritorio que reemplazan a los de Windows. En [`norbanner/`](../norbanner/LEEME.md) está la versión con Lena adentro | MIT |
| [KDE Connect](https://kdeconnect.kde.org) | Hacer sonar el celular y pasarle archivos | GPL |
| [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet), como [VST](https://github.com/Rygtx/DeepFilterNet-VST), y [VB-CABLE](https://vb-audio.com/Cable/) | Quitar el ruido del micrófono en las demás apps | MIT o Apache 2.0, AGPL 3; VB-CABLE es gratis, pero cerrado |

`entrenos` es un diario propio y no necesita nada.

`microfono` necesita `DeepFilterNet.dll` (la VST2) en `~/.lena/programas/DeepFilterNet` y VB-CABLE instalado, que al instalarse se pone como salida de sonido: hay que volver a escoger los parlantes. Después, «prende el micrófono limpio».

## Agregar uno

Copia un `.json` parecido en `%USERPROFILE%\.lena\conectados` y cámbialo. No hace falta reiniciar a Lena. Con `frases` le enseñas órdenes que hace al instante, sin pasar por Claude. Si el programa señala botones o casillas, `por_nombre.py` los nombra de una forma que sirve otro día, para que se puedan aprender como truco. Cada campo está explicado al comienzo de [`conectores.py`](../conectores.py).

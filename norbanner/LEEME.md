# El Norbanner que trae a Lena

[Norbanner](https://github.com/NobodyNot543/Norbanner) es la barra, el menú y el escritorio que reemplazan a los de Windows. Es de sus autores, con licencia MIT, y no viene aquí: `lena.patch` son solo los cambios, sobre la versión 0.2.44.

| Qué agrega | Cómo se usa |
|---|---|
| Su botón en la barra, junto a la campana | Un clic es como llamarla; si está hablando, la calla. El aro dice qué hace: quieto te oye, girando piensa, grueso habla, y con «!» espera un permiso. Clic derecho: escribirle, mi día, micrófono y ajustes |
| Sus avisos en el centro de notificaciones | Quedan ahí para leerlos después |
| «Decirle a Lena» en el menú | Tecla de Windows, escribes y Enter |
| El neón se prende con su color mientras te atiende | Solo si tienes el neón encendido; después vuelve a la canción |
| El fondo de Wallpaper Engine no parpadea al volver al escritorio | Ese programa lo cierra cuando una ventana tapa la pantalla. Queda puesta su última imagen hasta que el nuevo se le parezca un rato seguido, nueve segundos como mucho. Solo con una pantalla |
| La orden `notifications` | Abre ese centro desde afuera |

Con Lena cerrada, todo queda como en el oficial, y su botón la abre.

## Ponerlo y quitarlo

«Lena, usa tu Norbanner» y «vuelve al Norbanner oficial». Se cierra y se abre en unos segundos, y si el nuevo no abre, vuelve el que había. También:

    python conectados/norbanner/norbanner.py version lena|oficial

Actualizar Norbanner desde sus ajustes pone el oficial y quita a Lena. Para tenerla en la versión nueva hay que pasar los cambios y construirlo otra vez. Por eso esta versión no busca ni ofrece ninguna.

## Construirlo

    python norbanner/construir.py

Tarda unos diez minutos. Necesita git, y [Rust](https://rustup.rs) en `~/.lena/rust` (unos 2 GB, sin tocar el resto del PC): `RUSTUP_HOME` en `rustup`, `CARGO_HOME` en `cargo`, la versión `stable-x86_64-pc-windows-gnu` y su componente `llvm-tools`. No hace falta Visual Studio.

Con `--probar` corre antes sus pruebas. El código queda en `~/.lena/norbanner/codigo`, en la rama `lena`; para actualizar el parche, `git diff --binary v0.2.44`.

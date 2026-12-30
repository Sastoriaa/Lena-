# Pear, con una puerta para Lena

[Pear Desktop](https://github.com/pear-devs/pear-desktop) 3.12.1 (licencia MIT, en `LICENSE.pear.txt`) con unos cambios, que están en `pear.patch`:

- **Una puerta** (`src/plugins/lena`), que solo atiende a `127.0.0.1` y a quien traiga la clave. La clave la inventa Lena, y ninguna página web puede usarla.
- **Abre escondido** con `--escondida`, y la música arranca sin que nadie haga clic. Al cerrarlo con la X se esconde y sigue sonando.
- **Sus datos van aparte,** en `~/.lena/pear`: no se mezcla con un Pear normal. No se actualiza solo, porque se perderían los cambios.

Lo que sabe hacer dentro de la página está en `pagina.js`. Se puede cambiar sin volver a construir: se lee cada vez que abre.

Para construirlo, con Node 22 o posterior:

```powershell
git clone --depth 1 --branch v3.12.1 https://github.com/pear-devs/pear-desktop
cd pear-desktop
git apply <carpeta de Lena>\pear-lena\pear.patch
npx pnpm@12 install --frozen-lockfile
npx pnpm@12 exec electron-vite build
npx pnpm@12 exec electron-builder --win dir --x64 -p never -c lena-builder.yml
```

Y se copia lo que quede en `pack\win-unpacked` a `%USERPROFILE%\.lena\programas\Pear`.

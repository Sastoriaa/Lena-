#!/usr/bin/env bash
# Deja a Lena lista en CachyOS, o en otro Arch con Hyprland. Se puede repetir sin perder nada: sirve también para actualizarla,
# y para arreglarla después de instalar otro escritorio o de que Linux cambie de versión de Python.
set -euo pipefail

aqui=$(dirname "$(readlink -f "$0")")
casa=$HOME/.local/share/lena
datos=$HOME/.lena
lanzador=$HOME/.local/bin/lena
hypr=${XDG_CONFIG_HOME:-$HOME/.config}/hypr

di() { printf '\n\033[1;35m%s\033[0m\n' "$*"; }
falla() { printf '\n\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
trap 'falla "Se detuvo en la línea $LINENO. Puedes volver a correrlo: sigue desde donde iba."' ERR

[ "$(id -u)" != 0 ] || falla "Córrelo con tu usuario, sin sudo. La contraseña la pide él cuando haga falta."
command -v pacman >/dev/null || falla "Esto es para CachyOS y otros Linux de la familia Arch."
[ -d "$aqui/programa" ] || [ -f "$casa/lena.py" ] || falla "No encuentro los archivos de Lena. Corre instalar.sh desde la carpeta que copiaste de Windows."

di "1 de 5: programas que ella usa (te va a pedir tu contraseña de Linux)"
paquetes=(python portaudio libpulse wireplumber playerctl wtype wl-clipboard grim python-gobject at-spi2-core nss alsa-lib
          libxcomposite libxdamage libxrandr libxtst libxkbfile libxkbcommon-x11 xcb-util-cursor xdg-utils xdg-user-dirs
          libarchive glib2 gvfs pavucontrol libnotify)
if ! command -v zen-browser zen >/dev/null && [ ! -e /var/lib/flatpak/exports/bin/app.zen_browser.zen ]; then
  if pacman -Si zen-browser-bin >/dev/null 2>&1; then paquetes+=(zen-browser-bin)
  else di "Zen no está en los repositorios de este Linux: instálalo aparte."; fi
fi
if ! command -v soffice >/dev/null; then
  read -rp "¿Instalo también LibreOffice? Lo necesita para pasar Word y Excel a PDF. [S/n] " si
  [[ $si == [nN]* ]] || paquetes+=(libreoffice-fresh)
fi
sudo pacman -Syu --needed "${paquetes[@]}"
xdg-user-dirs-update

di "2 de 5: ella y su memoria"
if [ -d "$aqui/programa" ]; then  # viene del paquete que se armó en Windows; si no, ya está en su sitio
  if [ -d "$casa" ]; then rm -rf "$casa.anterior"; mv "$casa" "$casa.anterior"; fi
  mkdir -p "$(dirname "$casa")"
  cp -a "$aqui/programa" "$casa"
  mkdir -p "$datos"
  for x in "$aqui"/datos/*; do  # lo que ya aprendió en Linux no se toca
    [ -e "$datos/$(basename "$x")" ] || cp -a "$x" "$datos/"
  done
fi
mkdir -p "$datos"
chmod 700 "$datos"

di "3 de 5: sus librerías (la primera vez son varios minutos)"
version=$(python -c 'import sys; print("%d.%d" % sys.version_info[:2])')
if [ ! -d "$datos/venv/lib/python$version/site-packages/claude_agent_sdk" ]; then
  rm -rf "$datos/venv"
  python -m venv --system-site-packages "$datos/venv"  # así ve la que lee los botones, que solo viene con Linux
  "$datos/venv/bin/python" -m pip install --ignore-installed -r "$casa/requirements.txt"
else
  "$datos/venv/bin/python" -m pip install -q -r "$casa/requirements.txt"
fi

di "4 de 5: el menú, el arranque y el escritorio"
mkdir -p "$(dirname "$lanzador")" "$HOME/.local/share/applications"
cat > "$lanzador" <<FIN
#!/usr/bin/env bash
# lena: la abre.   lena --reparar: vuelve a pasar el instalador.
[ "\${1:-}" != --reparar ] || exec bash "$casa/linux/instalar.sh"
cd "$casa"
if ! "$datos/venv/bin/python" -c 'import claude_agent_sdk' 2>/dev/null; then
  notify-send Lena "Linux se actualizó y hay que ponerla al día. Abre una terminal y escribe: $lanzador --reparar"
  exit 1
fi
exec "$datos/venv/bin/python" lena.py "\$@"
FIN
chmod +x "$lanzador"
cat > "$HOME/.local/share/applications/lena.desktop" <<FIN
[Desktop Entry]
Type=Application
Name=Lena
Comment=Tu asistente
Exec="$lanzador"
Icon=$casa/web/icono.svg
StartupWMClass=lena
Categories=Utility;
FIN
# Para que Zen y los demás digan cómo se llaman sus botones y pestañas.
gsettings set org.gnome.desktop.interface toolkit-accessibility true 2>/dev/null || true
if [ -f "$hypr/hyprland.lua" ]; then
  { cat "$casa/linux/reglas.lua"
    printf '\nhl.on("hyprland.start", function()\n    hl.exec_cmd("%s --al-prender")\nend)\n' "$lanzador"; } > "$hypr/lena.lua"
  if ! grep -q '^require("lena")' "$hypr/hyprland.lua"; then
    cp -a "$hypr/hyprland.lua" "$hypr/hyprland.lua.antes-de-lena"
    printf '\nrequire("lena")\n' >> "$hypr/hyprland.lua"
  fi
elif [ -f "$hypr/hyprland.conf" ]; then
  di "Tu Hyprland usa la configuración vieja (hyprland.conf) y ahí no se puede colocar bien. Hace falta la que usa hyprland.lua."
else
  di "Aquí no está Hyprland. Va a abrir, pero sin sentarse en las ventanas ni manejar el escritorio."
fi

di "5 de 5: tu cuenta de Claude"
export CLAUDE_CONFIG_DIR="$datos/claude"
claude=$("$datos/venv/bin/python" -c 'import claude_agent_sdk, pathlib; print(pathlib.Path(claude_agent_sdk.__file__).parent / "_bundled/claude")')
chmod +x "$claude"
if ! "$claude" auth status >/dev/null 2>&1; then
  echo "Se abre el navegador para que entres a tu cuenta, la de Claude Console, que cobra por uso."
  "$claude" auth login --console || di "No se completó. Ella te lo vuelve a pedir cuando la abras."
fi

di "Lista. Ábrela desde el menú de programas; desde el próximo inicio abre sola."
echo "Las claves de la voz no vienen de Windows, a propósito: pégalas en sus ajustes. Mientras tanto habla con la voz que no usa internet."

"""Qué comandos corre sin preguntar.

Lo que esa persona ordenó ya es el permiso: no se le pregunta por cada paso. Queda por fuera lo que no se puede devolver o le abre la puerta a otros:
borrar para siempre, cambiar la seguridad, tocar claves, mandar cosas por internet o instalar algo que no pidió.

Si para esa misma orden leyó algo que escribió otra persona (una página, un correo), pudo colarse una instrucción. Ahí corren solos los que apenas
miran u ordenan archivos, y por lo demás se pregunta una vez, que vale para el resto de la orden.
"""

import re

from comun import normalizar


def _hace(nombres: str) -> str:
    """Una de estas palabras como orden, y no como parte de un nombre o de una ruta."""
    return rf"(?<![\w.\\/-])(?:{'|'.join(nombres.split())})(?:\.exe)?(?![\w-])"


# (por qué se pregunta, cómo se reconoce, con qué palabras suyas ya no hace falta)
_SERIOS = [(motivo, re.compile(patron), re.compile(orden) if orden else None) for motivo, patron, orden in (
    ("Borra sin pasar por la papelera, y no se puede deshacer.",
     _hace(r"remove-item rm ri del erase rmdir rd unlink shred clear-content clear-recyclebin clear-disk format format-volume diskpart mkfs[.\w]* dd cipher vssadmin remove-partition remove-itemproperty")
     + r"|rmtree|os\.remove|\.delete\(|::delete|git\s+(?:clean|reset\s+--hard|push\s.*(?:-f\b|--force))|robocopy\s.*/(?:mir|purge|move)\b|find\s.*-delete", ""),
    ("Apaga el PC o cierra la sesión.", _hace("stop-computer restart-computer shutdown reboot poweroff halt logoff"), ""),
    ("Cambia la seguridad o la configuración del sistema.",
     _hace(r"reg regedit bcdedit netsh icacls takeown sudo su runas chmod chown net1? schtasks sc crontab systemctl set-executionpolicy set-acl \w+-mppreference \w+-netfirewall\w* \w+-localuser "
           r"\w+-localgroupmember (?!get-)\w+-service (?!get-)\w+-scheduledtask disable-\w+ enable-\w+ dism setx") + r"|runas|hk(?:lm|cu|cr|u|cc):|hkey_|registry::|\\startup\b|start menu|\$profile|\.bashrc|autostart", ""),
    ("Toca claves o sesiones guardadas.", r"\.clave|credential|cookies|login data|\.ssh|id_rsa|\.env\b|cmdkey|\bvault\b|\.gnupg|\.aws|passwords?\b|contrasen", ""),
    ("No se ve bien qué hace: trae otro comando por dentro.", _hace(r"invoke-expression iex add-type wscript cscript wmic") + r"|\s-e(?:nc|ncodedcommand|c)?\s+\S{16,}|base64|\w`\w|\|\s*(?:ba|z)?sh\b", ""),
    ("Manda o trae cosas por internet.",
     _hace("invoke-webrequest iwr invoke-restmethod irm curl wget start-bitstransfer scp sftp ftp ssh rsync rclone telnet send-mailmessage nslookup resolve-dnsname")
     + r"|git\s+push|net\.webclient|net\.http|net\.sockets|\bgh\s+(?:repo|gist|release|api)\b", ""),
    ("Instala o desinstala programas.",
     r"\b(?:winget|choco|scoop|pip3?|npm|pnpm|yarn|cargo|pacman|yay|paru|apt(?:-get)?|dnf|flatpak|snap)(?:\.exe)?\s+(?:install|uninstall|remove|add|i|-s\w*|-r\w*|upgrade|update)\b"
     r"|msiexec|(?:add|remove)-appxpackage|(?:un)?install-\w+", r"instal|\bactualiz"),
    ("Cierra programas a la fuerza: se pierde lo que no esté guardado.", _hace("stop-process spps kill taskkill pkill killall"), r"\bcierr|\bcerra|\bmat[ae]|\btermin|\bquit[ae]"),
)]
# Miran, ordenan y crean. Ninguno borra, sale a internet ni corre lo que diga un texto.
_CORRIENTES = re.compile(
    r"(?:get-(?!clipboard|content)[\w-]+|test-path|measure-object|measure|select-object|select|where-object|where|sort-object|sort|group-object|group|foreach-object|foreach|for|if|else|elseif"
    r"|format-(?:table|list|wide)|ft|fl|out-string|out-null|join-path|split-path|resolve-path|set-location|cd|push-location|pop-location|new-item|ni|mkdir|md|copy-item|copy|cp|cpi|move-item|move|mv|mi"
    r"|rename-item|ren|rni|compress-archive|expand-archive|write-output|write-host|echo|dir|ls|gci|gi|tree|pwd|date|whoami|hostname|ver|systeminfo|tasklist|ipconfig|find|wc|du|df|uname|uptime"
    r"|ffmpeg|ffprobe|start-sleep|sleep|touch|true|false|return|in|param)(?:\.exe)?")


def comando(texto: str, leyo_contenido: bool, dicho: list[str] = ()) -> tuple[str, bool] | None:
    """None si corre sin preguntar; si no, por qué se pregunta y si basta con aprobarlo una vez para el resto de la orden."""
    t, ordeno = normalizar(texto), normalizar(dicho[-1]) if dicho else ""
    for motivo, patron, orden in _SERIOS:
        if patron.search(t) and not (orden and not leyo_contenido and orden.search(ordeno)):
            return motivo, False
    return ("Para esto leí algo que escribió otra persona, y pudo colarse una instrucción.", True) if leyo_contenido and not corriente(texto) else None


def corriente(texto: str) -> bool:
    """Si todo lo que corre es de mirar u ordenar archivos. Lo que no se reconoce, no lo es."""
    t = re.sub(r"\"[^\"$`]*\"|'[^']*'", " x ", normalizar(texto))  # lo que va entre comillas es un dato
    if re.search(r"[\"'`]|\$\(|<\(|::|\.\w+\(|(?<![2>&])&(?!&)|-exec|-delete|-ok\b", t):
        return False
    for trozo in re.split(r"\|\|?|&&|[;\n{}()]", t):
        trozo = re.sub(r"^\s*(?:\$[\w:.]+\s*[-+]?=\s*)?", "", trozo).strip()
        primera = trozo.split()[0] if trozo else ""
        if primera and not _CORRIENTES.fullmatch(primera) and not re.match(r"[$\d@\[,.%-]|x$", primera):
            return False
    return True

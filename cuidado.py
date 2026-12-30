"""Qué comandos corre sin preguntar.

Lo que esa persona ordenó ya es el permiso: no se le pregunta por cada paso. Queda por fuera lo que no se puede devolver o le abre la puerta a otros:
borrar para siempre, cambiar la seguridad, tocar claves, mandar cosas por internet o instalar algo que no pidió. Mirar nunca pregunta.

Si para esa misma orden leyó algo que escribió otra persona (una página, un correo), pudo colarse una instrucción. Ahí corren solos los que apenas
miran, ordenan o escriben archivos, y por lo demás se pregunta una vez, que vale para el resto de la orden.
"""

import re

from comun import LINUX, normalizar

EJECUTABLES = {".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
               ".msi", ".scr", ".reg", ".lnk", ".url", ".pif", ".cpl", ".dll", ".jar", ".py", ".pyw", ".rb", ".sh", ".bash", ".zsh",
               ".fish", ".desktop", ".appimage", ".run", ".lua", ".service"}


def _hace(nombres: str) -> str:
    """Una de estas palabras como orden, y no como parte de un nombre o de una ruta."""
    return rf"(?<![\w.\\/-])(?:{'|'.join(nombres.split())})(?:\.exe)?(?![\w-])"


def _al_empezar(nombres: str) -> str:
    """Las que también son palabras de todos los días, como «del» o «su»: solo cuentan donde va una orden."""
    return (r"(?:\A|[;|&({\n\"'!=]|(?<![\w-])(?:/[ck]|-c|-command|-filepath|-exec|start|start-process|saps|then|do|else|exec|env|wsl|xargs(?:\s+-\S+)*))\s*"
            rf"(?:{'|'.join(nombres.split())})(?:\.exe)?(?![\w-])")


_CAMBIA = (_hace(r"(?:set|new|copy|move|rename|clear)-item\w* (?:set|add)-content out-file export-\w+ tee(?:-object)? ni sp si cp cpi copy mv mi move ren rni md mkdir ac")
           + r"|createshortcut|\.save\(|\.setvalue\(|::setvalue|createsubkey|::(?:write|append|copy|move|create)\w*\(|(?<![\d*&=-])>(?!\s*(?:\$null|/dev/null))")
_DEL_SISTEMA = r"hk(?:lm|cu|cr|u|cc):|hkey_|registry::|registry\]|\\startup\b|start menu|\$profile|\.bashrc|autostart"

# (por qué se pregunta, qué orden lo hace, qué cosa toca, con qué palabras suyas ya no hace falta)
_NADA = r"(?!)"
_SERIOS = [(motivo, re.compile(hace), re.compile(toca), re.compile(orden)) for motivo, hace, toca, orden in (
    ("Borra sin pasar por la papelera, y no se puede deshacer.",
     _hace(r"remove-item rm rmdir clear-content clear-recyclebin clear-disk format-volume diskpart mkfs[.\w]* vssadmin remove-partition remove-itemproperty")
     + "|" + _al_empezar("del ri rd erase unlink shred format dd cipher")
     + r"|(?:foreach-object|foreach|%)\s+(?:-membername\s+)?delete\b|rmtree|os\.remove|\.delete\(|::delete|git\s+(?:clean|reset\s+--hard|push\s.*(?:-f\b|--force))|robocopy\s.*/(?:mir|purge|move)\b|find\s.*-delete", _NADA, _NADA),
    ("Apaga el PC o cierra la sesión.", _hace("stop-computer restart-computer shutdown reboot poweroff logoff") + "|" + _al_empezar("halt"), _NADA, _NADA),
    ("Cambia la seguridad o la configuración del sistema.",
     _al_empezar(r"(?:reg|sc|schtasks)(?!(?:\.exe)?\s+/?query) su net1?") + "|"
     + _hace(r"regedit bcdedit netsh icacls takeown sudo runas chmod chown crontab systemctl set-executionpolicy set-acl \w+-mppreference \w+-netfirewall\w* \w+-localuser "
           r"\w+-localgroupmember (?!get-)\w+-service (?!get-)\w+-scheduledtask disable-\w+ enable-\w+ dism setx") + "|runas",
     rf"(?s:\A(?=.*(?:{_CAMBIA}))(?=.*(?:{_DEL_SISTEMA})))", _NADA),
    ("Toca claves o sesiones guardadas.", _NADA, r"\.clave|credential|cookies|login data|\.ssh|id_rsa|\.env\b|cmdkey|\bvault\b|\.gnupg|\.aws|passwords?\b|contrasen", _NADA),
    ("No se ve bien qué hace: trae otro comando por dentro.", _hace(r"invoke-expression iex wscript cscript wmic") + r"|\s-e(?:nc|ncodedcommand|c)?\s+\S{16,}|base64|\|\s*(?:ba|z)?sh\b", _NADA, _NADA),
    ("Manda o trae cosas por internet.",
     _hace("invoke-webrequest iwr invoke-restmethod irm curl wget start-bitstransfer scp sftp ftp ssh rsync rclone telnet send-mailmessage nslookup resolve-dnsname")
     + r"|git\s+push|net\.webclient|net\.http|net\.sockets|\bgh\s+(?:repo|gist|release|api)\b", _NADA, r"\bdescarg|\bbaj[ae]|\bsub[ei]|\binternet|\bweb\b|\bpagina|\blink|\benlace"),
    ("Instala o desinstala programas.",
     r"\b(?:winget|choco|scoop|pip3?|npm|pnpm|yarn|cargo|pacman|yay|paru|apt(?:-get)?|dnf|flatpak|snap)(?:\.exe)?\s+(?:install|uninstall|remove|add|i|-s\w*|-r\w*|upgrade|update)\b"
     r"|msiexec|(?:add|remove)-appxpackage|(?:un)?install-\w+", _NADA, r"instal|\bactualiz"),
    ("Cierra programas a la fuerza: se pierde lo que no esté guardado.", _hace("stop-process spps taskkill pkill killall") + "|" + _al_empezar("kill"), _NADA, r"\bcierr|\bcerra|\bmat[ae]|\btermin|\bquit[ae]"),
)]
_REPETIBLES = ("Manda o trae",)  # con aprobarlo una vez basta para el resto de la orden, si no leyó nada ajeno

# Miran, ordenan, crean y escriben. Ninguno borra, sale a internet ni corre lo que diga un texto.
_CORRIENTES = re.compile(
    r"(?:get-(?!clipboard)[\w-]+|test-path|measure-object|measure|select-object|select|select-string|where-object|where|\?|%|sort-object|sort|group-object|group|compare-object|foreach-object|foreach|for|if|else|elseif"
    r"|while|do|try|catch|finally|break|continue|exit|return|in|param|true|false|convert(?:to|from)-(?:json|csv|html|stringdata)|import-csv|export-csv|set-content|add-content|out-file|tee-object|tee"
    r"|format-(?:table|list|wide)|ft|fl|out-string|out-null|join-path|split-path|resolve-path|set-location|cd|push-location|pop-location|new-item|ni|mkdir|md|copy-item|copy|cp|cpi|move-item|move|mv|mi"
    r"|rename-item|ren|rni|compress-archive|expand-archive|write-output|write-host|echo|dir|ls|gci|gi|gc|cat|type|head|tail|grep|findstr|tree|pwd|date|whoami|hostname|ver|systeminfo|tasklist|ipconfig|find|wc|du|df"
    r"|uname|uptime|assoc|ftype|ffmpeg|ffprobe|start-sleep|sleep|touch)(?:\.exe)?")
# Lo que de .NET apenas lee o calcula
_INOFENSIVO = re.compile(
    r"\[(?:system\.)?(?:io\.file\]::(?:read|exists|getlast|getcreation)\w*|io\.streamreader\]::new|io\.directory\]::(?:get|exists|enumerate)\w*|io\.path\]::\w+|(?:text\.)?\w*encoding\]::\w+|console\]::(?:outputencoding|inputencoding|out\b)"
    r"|(?:math|datetime|timespan|string|char|convert|regex|guid|cultureinfo|globalization\.cultureinfo|stringcomparison|drawing\.[\w.]+|net\.webutility)\]::\w+|environment\]::(?:getfolderpath|newline|machinename)|(?:microsoft\.)?win32\.registry\]::getvalue)"
    r"|\.(?:replace|split|trim|trimstart|trimend|tostring|contains|startswith|endswith|substring|tolower|toupper|padleft|padright|indexof|lastindexof|add|adddays|addhours|addminutes|addseconds|addmonths"
    r"|containskey|getenumerator|gettype|insert|normalize|match|matches|count|dispose|where|foreach|toarray|sort|reverse|equals|compareto|save|drawimage|clone|rotateflip|readline|readtoend|close)(?=\()"
    r"|\bnew-object\s+(?:-typename\s+)?(?:system\.)?(?:drawing|text|collections|globalization|timespan|datetime)[\w.\[\]]*")
# Con qué puede empezar algo que no corre nada. En PowerShell, una variable o un texto sueltos solo se muestran; en Linux se ejecutan.
_DATO = re.compile(r"\d[\d.]*(?!\w)|[\[-]" if LINUX else r"\d[\d.]*(?:[kmgt]b)?(?!\w)|[$@\[,+-]|\.\w|x$")
# Delante de lo que de verdad corre: «$x =», «return», «$x in»
_ANTES = re.compile(r"\s*(?:(?:\[[\w.\[\]]+\]\s*)?\$[^=]*=|return\b|exit\b|throw\b|\$\w+\s+in\b)\s*" if not LINUX else r"\s*\w+=(?=\s*$)")
_TRAEN_TEXTO = re.compile(_hace("get-content gc cat type head tail grep findstr select-string import-csv convertfrom-\\w+ get-winevent get-eventlog") + r"|::read")
_DE_AFUERA = re.compile(r"https?:|\bdownloads?\b|descargas|clipboard|portapapeles|whatsapp|telegram|discord|outlook|thunderbird|mozilla|\\zen\\|chrome|\.(?:eml|msg|html?|mhtml)\b|(?:\$home|\$env:userprofile|users\\\w+)['\"]?\\?\s.*-recurse")


def comando(texto: str, leyo_contenido: bool, dicho: list[str] = ()) -> tuple[str, bool] | None:
    """None si corre sin preguntar; si no, por qué se pregunta y si basta con aprobarlo una vez para el resto de la orden."""
    t, ordeno = normalizar(texto), normalizar(dicho[-1]) if dicho else ""
    suelto, sencillo = _sin_textos(t) or t, corriente(texto)
    for motivo, hace, toca, orden in _SERIOS:  # si nada de lo que corre lee un texto como orden, lo que va entre comillas no hace nada
        if motivo.startswith("Manda o trae") and not leyo_contenido and _de_este_pc(t):
            continue
        if (hace.search(suelto if sencillo else t) or toca.search(t)) and (leyo_contenido or not orden.search(ordeno)):
            return motivo, not leyo_contenido and motivo.startswith(_REPETIBLES)
    if re.search(r"\w`[a-z]", suelto):
        return "No se ve bien qué hace: tiene un nombre partido.", False
    return ("Para esto leí algo que escribió otra persona, y pudo colarse una instrucción.", True) if leyo_contenido and not sencillo else None


def _de_este_pc(t: str) -> bool:
    """Si todas sus direcciones son de este PC, no sale nada a internet. A la puerta de Lena no: ahí se aprueban los permisos."""
    sitios = re.findall(r"https?://([^/\s\"';)]*)", t)
    otro = re.search(r"(?<![\w$.-])[\w-]+\.[\w-]+", re.sub(r"https?://[^/\s\"';)]*", " ", t))  # «curl otro.com http://127.0.0.1…»
    return bool(sitios) and not otro and all(re.fullmatch(r"(?:127\.0\.0\.1|localhost):(?!0*8765\b)\d+", s) for s in sitios) and not re.search(_hace("start-bitstransfer scp sftp ftp ssh rsync rclone telnet send-mailmessage") + r"|git\s+push|\bgh\s", t)


def trae_texto(texto: str) -> bool:
    """Si lo que devuelve puede ser lo que dice un archivo, y no solo nombres de archivos y programas."""
    return bool(_TRAEN_TEXTO.search(normalizar(texto))) or not corriente(texto)


def de_afuera(texto: str) -> bool:
    """Si toca algo que llega de otras personas: internet, las descargas, el correo, los chats, lo copiado."""
    return bool(_DE_AFUERA.search(normalizar(texto)))


def _sin_textos(t: str) -> str | None:
    """El comando sin lo que va entre comillas, que es un dato. De un texto se deja lo que corre por dentro, en «$(…)». None si no cierra."""
    def seguir(i: int, hasta: str) -> tuple[str, int]:
        sale = []
        while i < len(t):
            c = t[i]
            if c == hasta:
                return "".join(sale), i + 1
            if c in "({":
                tabla = c == "{" and t[i - 1:i] == "@"
                dentro, i = seguir(i + 1, ")" if c == "(" else "}")
                if tabla:  # los nombres de «@{nombre = valor}» no corren nada
                    dentro = re.sub(r"\{[^{}]*\}|(^|[;\n])\s*\w+\s*=", lambda m: m[0] if m[0][0] == "{" else f"{m[1]} ", dentro)
                sale.append(f"({dentro})")
            elif not LINUX and t[i:i + 2] in ("@'", '@"') and (fin := t.find(f"\n{t[i + 1]}@", i)) > 0:
                if t[i + 1] == '"' and "$(" in t[i:fin]:
                    raise ValueError
                sale.append(" x ")
                i = fin + 3
            elif c == "'":
                propiedad = re.search(r"[\w)\]]\.$", t[max(0, i - 2):i])  # «(…).'(default)'»
                i = t.index("'", i + 1) + 1
                sale.append("x" if propiedad else " x ")
            elif c == '"':
                i += 1
                corre = []
                while t[i] != '"':
                    if LINUX and t[i] == "`":
                        raise ValueError
                    if t.startswith("$(", i):
                        dentro, i = seguir(i + 2, ")")
                        corre.append(f"({dentro})")
                    else:
                        i += 2 if t[i] == ("\\" if LINUX else "`") else 1
                i += 1
                sale.append(" x " + "".join(corre))
            else:
                sale.append(c)
                i += 1
        if hasta:
            raise ValueError
        return "".join(sale), i
    try:
        return seguir(0, "")[0]
    except (ValueError, IndexError, RecursionError):
        return None


def corriente(texto: str) -> bool:
    """Si todo lo que corre es de mirar, ordenar o escribir archivos. Lo que no se reconoce, no lo es."""
    entero = normalizar(texto)
    t = _sin_textos(re.sub(r"`\r?\n", " ", entero))
    if t is None or re.search(_CAMBIA, t) and any(re.search(rf"\w{re.escape(x)}\b", entero) for x in EJECUTABLES):
        return False  # lo segundo dejaría listo algo que después corre solo
    t = _INOFENSIVO.sub(" 1", re.sub(r"\badd-type\s+-assemblyname\s+[\w.]+|\bregistry::(?=hkey_)", " 1 ", t)) if not LINUX else t
    if re.search(r"[\"'`]|<\(|::|\.\w+\(|(?<![2>&])&(?!&)|-exec|-delete|-ok\b|(?:foreach-object|foreach|%)\s+(?:-membername\s+)?[a-z_]" + (r"|\$\(" if LINUX else ""), t):
        return False
    for trozo in re.split(r"\|\|?|&&|[;\n{}()]", t):
        while antes := _ANTES.match(trozo):
            trozo = trozo[antes.end():]
        palabras = trozo.split()
        if [x.removesuffix(".exe") for x in palabras[:2]] == ["cmd", "/c"]:
            palabras = palabras[2:]
            if not palabras or not _CORRIENTES.fullmatch(palabras[0]):
                return False
        if palabras and not _CORRIENTES.fullmatch(palabras[0]) and not _DATO.match(palabras[0]):
            return False
    return True

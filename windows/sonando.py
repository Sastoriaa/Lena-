"""Qué canción suena, según los controles multimedia de Windows."""

from guion import Guion

_GUION = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime, System.Drawing
$tipo = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$datos = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime]
$flujo = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$tarea = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$abrir = [System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsStream' -and $_.GetParameters().Count -eq 1 } | Select-Object -First 1
function Esperar($op, $t) { $k = $tarea.MakeGenericMethod($t).Invoke($null, @($op)); if ($k.Wait(3000)) { $k.Result } }
$gestor = Esperar ($tipo::RequestAsync()) $tipo
$formas = @{}  # la carátula se mide una vez por canción
while ($null -ne [Console]::In.ReadLine()) {
    $r = @{ suena = $null }
    foreach ($s in $gestor.GetSessions()) {
        if ($s.SourceAppUserModelId -eq 'Lena') { continue }  # la que anuncia ella ya la sabe
        try {
            if ("$($s.GetPlaybackInfo().PlaybackStatus)" -ne 'Playing') { continue }
            $p = Esperar $s.TryGetMediaPropertiesAsync() $datos
            if (-not $p.Title -or ($r.suena -and -not $p.Artist)) { continue }
            $clave = "$($p.Title)|$($p.Artist)"
            if (-not $formas.ContainsKey($clave) -and $p.Thumbnail) {
                if ($formas.Count -gt 500) { $formas.Clear() }
                $f = $abrir.Invoke($null, @((Esperar $p.Thumbnail.OpenReadAsync() $flujo)))
                $i = [Drawing.Image]::FromStream($f, $false, $false)
                $formas[$clave] = [Math]::Abs($i.Width - $i.Height) -le 0.03 * $i.Width
                $i.Dispose(); $f.Dispose()
            }
            $r.suena = @{ titulo = $p.Title; artista = $p.Artist; cuadrada = [bool]$formas[$clave]
                          duracion = [int]$s.GetTimelineProperties().EndTime.TotalSeconds }
            if ($p.Artist) { break }
        } catch {}
    }
    ConvertTo-Json -InputObject $r -Compress -Depth 3
}
"""


class Lector(Guion):
    def __init__(self):
        super().__init__(_GUION, "qué canción suena")

    def leer(self) -> dict | None:
        """{"titulo", "artista", "cuadrada", "duracion"}, o None si no suena nada con nombre."""
        return (self.preguntar() or {}).get("suena")

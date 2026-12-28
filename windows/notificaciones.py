"""Las notificaciones que Windows ya muestra, para enterarse de los correos de Outlook sin entrar a esa cuenta.

Windows solo las entrega a través de WinRT. PowerShell lo trae de fábrica, así que queda uno abierto en segundo plano
que contesta cuando se le pregunta y se cierra solo si ella se cierra.
"""

from guion import Guion

_GUION = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
$null = [Windows.UI.Notifications.Management.UserNotificationListener, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.UI.Notifications.NotificationKinds, Windows.UI.Notifications, ContentType = WindowsRuntime]
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$tarea = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0].MakeGenericMethod(
    [System.Collections.Generic.IReadOnlyList[Windows.UI.Notifications.UserNotification]])
$oyente = [Windows.UI.Notifications.Management.UserNotificationListener]::Current
while ($null -ne ($programa = [Console]::In.ReadLine())) {
    if ($oyente.GetAccessStatus() -ne 'Allowed') { '{"error": "sin permiso"}'; continue }
    $t = $tarea.Invoke($null, @($oyente.GetNotificationsAsync([Windows.UI.Notifications.NotificationKinds]::Toast)))
    $lista = @()
    if ($t.Wait(5000)) {
        foreach ($n in $t.Result) {
            try { $app = $n.AppInfo.AppUserModelId } catch { continue }
            if ($app -notmatch $programa) { continue }
            $textos = @($n.Notification.Visual.Bindings | ForEach-Object { $_.GetTextElements() } | ForEach-Object { [string]$_.Text })
            $lista += @{ id = $n.Id; hora = $n.CreationTime.LocalDateTime.ToString('s'); textos = $textos }
        }
    }
    ConvertTo-Json -InputObject @{ lista = $lista } -Compress -Depth 4
}
"""


class Lector(Guion):
    def __init__(self, programa: str = "Outlook"):
        super().__init__(_GUION, "las notificaciones de Windows")
        self.programa = programa

    def leer(self) -> list[dict]:
        """[{"id", "hora", "textos"}] de ese programa. Vacío si Windows no las da."""
        return (self.preguntar(self.programa) or {}).get("lista", [])

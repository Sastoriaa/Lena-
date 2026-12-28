package lena.asistente;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Al prender el celular Android no deja encender el micrófono solo: se deja un aviso, y con tocarlo basta. */
public final class Arranque extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(i.getAction()) || !Oido.ajustes(c).getBoolean("encendida", false)) return;
        NotificationManager n = c.getSystemService(NotificationManager.class);
        n.createNotificationChannel(new NotificationChannel("arranque", "Al prender el celular", NotificationManager.IMPORTANCE_DEFAULT));
        PendingIntent abrir = PendingIntent.getActivity(c, 2, new Intent(c, Pantalla.class), PendingIntent.FLAG_IMMUTABLE);
        n.notify(2, new Notification.Builder(c, "arranque").setSmallIcon(R.drawable.aviso).setContentTitle("Lena").setContentText("Tócame y te vuelvo a escuchar.")
                .setContentIntent(abrir).setAutoCancel(true).build());
    }
}

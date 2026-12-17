import os
import re
B = "android/app/src/main/java/com/wakestreak/app/"
MF = "android/app/src/main/AndroidManifest.xml"
if not os.path.isdir("android"):
    raise SystemExit(0)
os.makedirs(B, exist_ok=True)

FILES = {}
FILES["MainActivity.java"] = r'''package com.wakestreak.app;

import android.os.Build;
import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
  @Override
  public void onCreate(Bundle b) {
    registerPlugin(AlarmBridge.class);
    super.onCreate(b);
    if (Build.VERSION.SDK_INT >= 27) {
      setShowWhenLocked(true);
      setTurnScreenOn(true);
    }
  }
}
'''
FILES["AlarmBridge.java"] = r'''package com.wakestreak.app;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.Calendar;
import org.json.JSONArray;
import org.json.JSONObject;

@CapacitorPlugin(name = "AlarmBridge")
public class AlarmBridge extends Plugin {
  static final String PREFS = "wake_alarms";

  static boolean hasDays(JSONObject a) {
    JSONArray d = a.optJSONArray("days");
    if (d == null) return false;
    for (int i = 0; i < d.length(); i++) if (d.optInt(i) == 1) return true;
    return false;
  }

  static long nextTime(JSONObject a) {
    JSONArray d = a.optJSONArray("days");
    boolean any = hasDays(a);
    // An unscheduled one-time entry skipped by today's late-shift must not roll over to tomorrow.
    if (!any && !a.optString("skip", "").isEmpty()) return -1;
    Calendar now = Calendar.getInstance();
    for (int i = 0; i < 8; i++) {
      Calendar t = (Calendar) now.clone();
      t.add(Calendar.DAY_OF_YEAR, i);
      t.set(Calendar.HOUR_OF_DAY, a.optInt("h"));
      t.set(Calendar.MINUTE, a.optInt("m"));
      t.set(Calendar.SECOND, 0);
      t.set(Calendar.MILLISECOND, 0);
      int idx = (t.get(Calendar.DAY_OF_WEEK) + 5) % 7;
      boolean dayOk = !any || (d != null && d.optInt(idx) == 1);
      String ds = t.get(Calendar.YEAR) + "-" + String.format("%02d", t.get(Calendar.MONTH) + 1) + "-" + String.format("%02d", t.get(Calendar.DAY_OF_MONTH));
      if (t.getTimeInMillis() > now.getTimeInMillis() && dayOk && !ds.equals(a.optString("skip", ""))) return t.getTimeInMillis();
    }
    return -1;
  }

  static PendingIntent alarmIntent(Context c, int id) {
    Intent in = new Intent(c, AlarmReceiver.class).putExtra("id", id);
    return PendingIntent.getBroadcast(c, id, in, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
  }

  static boolean canScheduleExact(Context c) {
    if (Build.VERSION.SDK_INT < 31) return true;
    AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
    return am != null && am.canScheduleExactAlarms();
  }

  static boolean scheduleAll(Context c) {
    try {
      AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
      JSONArray list = new JSONArray(c.getSharedPreferences(PREFS, 0).getString("json", "[]"));
      for (int i = 0; i < list.length(); i++) {
        JSONObject a = list.getJSONObject(i);
        PendingIntent pi = alarmIntent(c, a.getInt("id"));
        am.cancel(pi);
        if (!a.optBoolean("on", true)) continue;
        long t = nextTime(a);
        if (t < 0) continue;
        PendingIntent show = PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        try {
          am.setAlarmClock(new AlarmManager.AlarmClockInfo(t, show), pi);
        } catch (SecurityException se) {
          am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, t, pi);
        }
      }
      return true;
    } catch (Exception e) {
      e.printStackTrace();
      return false;
    }
  }

  @PluginMethod
  public void exactAlarmStatus(PluginCall call) {
    JSObject o = new JSObject();
    o.put("granted", canScheduleExact(getContext()));
    call.resolve(o);
  }

  @PluginMethod
  public void requestExactAlarmAccess(PluginCall call) {
    Context c = getContext();
    try {
      if (Build.VERSION.SDK_INT >= 31 && !canScheduleExact(c)) {
        Intent i = new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
            Uri.parse("package:" + c.getPackageName()));
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        c.startActivity(i);
      }
      call.resolve();
    } catch (Exception e) {
      call.reject("Unable to open exact-alarm settings", e);
    }
  }

  @PluginMethod
  public void fullScreenIntentStatus(PluginCall call) {
    boolean granted = true;
    if (Build.VERSION.SDK_INT >= 34) {
      NotificationManager nm = (NotificationManager) getContext().getSystemService(Context.NOTIFICATION_SERVICE);
      try {
        java.lang.reflect.Method method = nm == null ? null : nm.getClass().getMethod("canUseFullScreenIntent");
        granted = method != null && Boolean.TRUE.equals(method.invoke(nm));
      } catch (Exception e) { granted = false; }
    }
    JSObject o = new JSObject();
    o.put("granted", granted);
    call.resolve(o);
  }

  @PluginMethod
  public void requestFullScreenIntentAccess(PluginCall call) {
    Context c = getContext();
    try {
      if (Build.VERSION.SDK_INT >= 34) {
        NotificationManager nm = (NotificationManager) c.getSystemService(Context.NOTIFICATION_SERVICE);
        boolean allowed = false;
        try {
          java.lang.reflect.Method method = nm == null ? null : nm.getClass().getMethod("canUseFullScreenIntent");
          allowed = method != null && Boolean.TRUE.equals(method.invoke(nm));
        } catch (Exception e) {}
        if (!allowed) {
          Intent i = new Intent("android.settings.MANAGE_APP_USE_FULL_SCREEN_INTENT",
              Uri.parse("package:" + c.getPackageName()));
          i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
          c.startActivity(i);
        }
      }
      call.resolve();
    } catch (Exception e) {
      call.reject("Unable to open full-screen notification settings", e);
    }
  }

  @PluginMethod
  public void schedule(PluginCall call) {
    Context c = getContext();
    SharedPreferences sp = c.getSharedPreferences(PREFS, 0);
    try {
      AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
      JSONArray old = new JSONArray(sp.getString("json", "[]"));
      for (int i = 0; i < old.length(); i++) am.cancel(alarmIntent(c, old.getJSONObject(i).getInt("id")));
    } catch (Exception e) {}
    sp.edit().putString("json", call.getString("json", "[]")).apply();
    if (!scheduleAll(c)) {
      call.reject("Could not schedule alarms. Check Android alarm access and try again.");
      return;
    }
    call.resolve();
  }

  @PluginMethod
  public void getRinging(PluginCall call) {
    JSObject o = new JSObject();
    o.put("id", AlarmService.ringingId);
    call.resolve(o);
  }

  @PluginMethod
  public void stop(PluginCall call) {
    Context c = getContext();
    c.startService(new Intent(c, AlarmService.class).setAction("STOP"));
    call.resolve();
  }

  @PluginMethod
  public void snooze(PluginCall call) {
    Context c = getContext();
    c.startService(new Intent(c, AlarmService.class).setAction("SNOOZE"));
    call.resolve();
  }

  @PluginMethod
  public void confirm(PluginCall call) {
    Context c = getContext();
    c.startService(new Intent(c, AlarmService.class).setAction("CONFIRM"));
    call.resolve();
  }

  @PluginMethod
  public void askOverlay(PluginCall call) {
    Context c = getContext();
    try {
      if (Build.VERSION.SDK_INT >= 23 && !Settings.canDrawOverlays(c)) {
        Intent i = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + c.getPackageName()));
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        c.startActivity(i);
      }
    } catch (Exception e) {}
    call.resolve();
  }
}
'''
FILES["AlarmReceiver.java"] = r'''package com.wakestreak.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.PowerManager;
import org.json.JSONArray;
import org.json.JSONObject;

public class AlarmReceiver extends BroadcastReceiver {
  @Override
  public void onReceive(Context c, Intent i) {
    if (Intent.ACTION_BOOT_COMPLETED.equals(i.getAction()) || Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction())) {
      AlarmBridge.scheduleAll(c);
      return;
    }
    PowerManager pm = (PowerManager) c.getSystemService(Context.POWER_SERVICE);
    PowerManager.WakeLock handoff = null;
    try { handoff = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "WakeStreak:AlarmHandoff"); handoff.acquire(10000L); } catch (Exception e) {}
    int id = i.getIntExtra("id", -1);
    boolean again = i.getBooleanExtra("again", false);
    Intent s = new Intent(c, AlarmService.class).putExtra("id", id);
    try { if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(s); else c.startService(s); }
    finally { try { if (handoff != null && handoff.isHeld()) handoff.release(); } catch (Exception e) {} }
    if (again) return;
    try {
      SharedPreferences sp = c.getSharedPreferences(AlarmBridge.PREFS, 0);
      JSONArray list = new JSONArray(sp.getString("json", "[]"));
      for (int k = 0; k < list.length(); k++) {
        JSONObject a = list.getJSONObject(k);
        if (a.getInt("id") == id && !AlarmBridge.hasDays(a)) a.put("on", false);
      }
      sp.edit().putString("json", list.toString()).apply();
    } catch (Exception e) {}
    AlarmBridge.scheduleAll(c);
  }
}
'''
FILES["AlarmService.java"] = r'''package com.wakestreak.app;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.media.RingtoneManager;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.Vibrator;
import android.provider.Settings;
import android.speech.tts.TextToSpeech;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

public class AlarmService extends Service {
  static volatile int ringingId = -1;
  static volatile int lastId = -1;
  static final String CH = "wake_ring";
  MediaPlayer mp;
  PowerManager.WakeLock alarmWakeLock;
  Vibrator vib;
  TextToSpeech tts;
  Handler h = new Handler(Looper.getMainLooper());
  String speakText = "";
  boolean warnKind = false;

  @Override
  public IBinder onBind(Intent i) { return null; }

  JSONObject find(int id) {
    try {
      JSONArray l = new JSONArray(getSharedPreferences(AlarmBridge.PREFS, 0).getString("json", "[]"));
      for (int k = 0; k < l.length(); k++) if (l.getJSONObject(k).getInt("id") == id) return l.getJSONObject(k);
    } catch (Exception e) {}
    return null;
  }

  PendingIntent reRingIntent(int id) {
    Intent in = new Intent(this, AlarmReceiver.class).putExtra("id", id).putExtra("again", true);
    return PendingIntent.getBroadcast(this, 900000 + id, in, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
  }

  void cancelReRing() {
    try {
      if (lastId >= 0) ((AlarmManager) getSystemService(ALARM_SERVICE)).cancel(reRingIntent(lastId));
    } catch (Exception e) {}
  }

  void snoozeNow() {
    scheduleReRing(60000L);
    stopAll();
  }

  void scheduleReRing(long ms) {
    int id = lastId;
    if (id >= 0) {
      try {
        AlarmManager am = (AlarmManager) getSystemService(ALARM_SERVICE);
        PendingIntent show = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        long t = System.currentTimeMillis() + ms;
        am.setAlarmClock(new AlarmManager.AlarmClockInfo(t, show), reRingIntent(id));
      } catch (Exception e) {}
    }
  }

  void play(Uri u, boolean loop) throws Exception { play(u, loop, false); }

  void play(Uri u, boolean loop, boolean fallback) throws Exception {
    final MediaPlayer player = new MediaPlayer();
    mp = player;
    player.setAudioAttributes(new AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ALARM)
        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build());
    player.setDataSource(this, u);
    player.setLooping(loop);
    player.setWakeMode(this, PowerManager.PARTIAL_WAKE_LOCK);
    if (!loop) {
      player.setOnCompletionListener(new MediaPlayer.OnCompletionListener() {
        public void onCompletion(MediaPlayer m) { afterTone(); }
      });
    }
    player.setOnErrorListener(new MediaPlayer.OnErrorListener() {
      public boolean onError(MediaPlayer m, int what, int extra) {
        try { m.release(); } catch (Exception e) {}
        if (mp == m) mp = null;
        if (!fallback) {
          try {
            Uri d = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM);
            if (d == null) d = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE);
            if (d != null) { play(d, loop, true); return true; }
          } catch (Exception e) {}
        }
        afterTone();
        return true;
      }
    });
    player.setOnPreparedListener(new MediaPlayer.OnPreparedListener() {
      public void onPrepared(MediaPlayer m) {
        try { if (mp == m) m.start(); } catch (Exception e) { afterTone(); }
      }
    });
    player.prepareAsync();
  }

  void afterTone() {
    if (warnKind && speakText != null && !speakText.isEmpty()) {
      tts = new TextToSpeech(this, new TextToSpeech.OnInitListener() {
        public void onInit(int st) {
          if (st == TextToSpeech.SUCCESS && tts != null) {
            tts.setLanguage(Locale.getDefault());
            tts.speak(speakText, TextToSpeech.QUEUE_FLUSH, null, "w");
          }
        }
      });
      h.postDelayed(new Runnable() { public void run() { stopAll(); } }, 6000);
    } else {
      stopAll();
    }
  }

  void releaseMedia() {
    h.removeCallbacksAndMessages(null);
    if (mp != null) {
      try { mp.stop(); } catch (Exception e) {}
      try { mp.release(); } catch (Exception e) {}
    }
    mp = null;
    try { if (vib != null) vib.cancel(); } catch (Exception e) {}
    try { if (tts != null) { tts.stop(); tts.shutdown(); } } catch (Exception e) {}
    tts = null;
  }

  void stopAll() {
    releaseMedia();
    try { if (alarmWakeLock != null && alarmWakeLock.isHeld()) alarmWakeLock.release(); } catch (Exception e) {}
    alarmWakeLock = null;
    ringingId = -1;
    stopForeground(true);
    stopSelf();
  }

  @Override
  public int onStartCommand(Intent in, int flags, int startId) {
    String act = in == null ? null : in.getAction();
    if ("STOP".equals(act)) {
      JSONObject cur = find(lastId);
      if (ringingId >= 0 && cur != null && cur.optInt("check", 0) == 1) scheduleReRing(120000L);
      else cancelReRing();
      stopAll();
      return START_NOT_STICKY;
    }
    if ("CONFIRM".equals(act)) { cancelReRing(); stopAll(); return START_NOT_STICKY; }
    if ("SNOOZE".equals(act)) { snoozeNow(); return START_NOT_STICKY; }
    releaseMedia();
    try {
      PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
      if (alarmWakeLock != null && alarmWakeLock.isHeld()) alarmWakeLock.release();
      alarmWakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "WakeStreak:AlarmPlayback");
      alarmWakeLock.acquire(5 * 60 * 1000L);
    } catch (Exception e) {}
    int id = in == null ? -1 : in.getIntExtra("id", -1);
    JSONObject a = find(id);
    String kind = a == null ? "ring" : a.optString("kind", "ring");
    warnKind = "warn".equals(kind) || "nudge".equals(kind);
    boolean repeat = a != null && a.optBoolean("repeat", false);
    String label = a == null ? "Alarm" : a.optString("label", "Alarm");
    String task = a == null ? "" : a.optString("task", "");
    String tone = a == null ? "" : a.optString("tone", "");
    speakText = a == null ? "" : a.optString("speak", "");
    if (!warnKind) { ringingId = id; lastId = id; }

    Intent open = new Intent(this, MainActivity.class)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP).putExtra("ring", id);
    int fl = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
    PendingIntent fs = PendingIntent.getActivity(this, 1, open, fl);
    PendingIntent stop = PendingIntent.getService(this, 2, new Intent(this, AlarmService.class).setAction("STOP"), fl);
    PendingIntent snz = PendingIntent.getService(this, 3, new Intent(this, AlarmService.class).setAction("SNOOZE"), fl);
    NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
    Notification.Builder b;
    if (Build.VERSION.SDK_INT >= 26) {
      NotificationChannel ch = new NotificationChannel(CH, "Alarm ringing", NotificationManager.IMPORTANCE_HIGH);
      ch.setSound(null, null);
      ch.enableVibration(false);
      nm.createNotificationChannel(ch);
      b = new Notification.Builder(this, CH);
    } else {
      b = new Notification.Builder(this);
    }
    b.setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
        .setContentTitle("warn".equals(kind) ? "Coming up: " + label : label)
        .setContentText(warnKind ? (speakText.isEmpty() ? task : speakText) : (task.isEmpty() ? "Time to wake up" : task))
        .setCategory(Notification.CATEGORY_ALARM)
        .setContentIntent(fs);
    if (!warnKind) {
      b.setOngoing(true).setFullScreenIntent(fs, true)
          .addAction(0, "Snooze", snz)
          .addAction(0, "Dismiss", stop);
    }
    startForeground(warnKind ? 2 : 1, b.build());
    if (a == null) { stopAll(); return START_NOT_STICKY; }

    if (!warnKind) {
      try {
        if (Build.VERSION.SDK_INT < 23 || Settings.canDrawOverlays(this)) startActivity(open);
      } catch (Exception e) {}
    }

    boolean loop = !warnKind && repeat;
    try {
      if (tone.isEmpty()) throw new Exception("default");
      play(Uri.parse(tone), loop);
    } catch (Exception e) {
      try {
        if (mp != null) { mp.release(); mp = null; }
        Uri d = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM);
        if (d == null) d = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE);
        play(d, loop);
      } catch (Exception e2) { afterTone(); }
    }

    if (a.optBoolean("vib", true)) {
      try {
        vib = (Vibrator) getSystemService(VIBRATOR_SERVICE);
        if (loop) vib.vibrate(new long[] {0, 800, 600}, 0);
        else vib.vibrate(new long[] {0, 400, 200, 400}, -1);
      } catch (Exception e) {}
    }

    if (loop) {
      h.postDelayed(new Runnable() { public void run() { snoozeNow(); } }, 60000);
    } else {
      h.postDelayed(new Runnable() { public void run() { stopAll(); } }, warnKind ? 30000 : 120000);
    }
    return START_NOT_STICKY;
  }

  @Override
  public void onDestroy() {
    releaseMedia();
    try { if (alarmWakeLock != null && alarmWakeLock.isHeld()) alarmWakeLock.release(); } catch (Exception e) {}
    alarmWakeLock = null;
    super.onDestroy();
  }
}
'''
for name, src in FILES.items():
    open(B + name, "w", encoding="utf-8").write(src)

m = open(MF, encoding="utf-8").read()
if "AlarmService" not in m:
    block = ('    <service android:name=".AlarmService" android:exported="false" android:foregroundServiceType="mediaPlayback"/>\n'
             '    <receiver android:name=".AlarmReceiver" android:exported="false"><intent-filter>'
             '<action android:name="android.intent.action.BOOT_COMPLETED"/><action android:name="android.intent.action.MY_PACKAGE_REPLACED"/></intent-filter></receiver>\n  </application>')
    m = m.replace("</application>", block, 1)
if "TTS_SERVICE" not in m:
    m = m.replace("<application", '<queries><intent><action android:name="android.intent.action.TTS_SERVICE"/></intent></queries>\n    <application', 1)
for p in ["FOREGROUND_SERVICE", "FOREGROUND_SERVICE_MEDIA_PLAYBACK", "USE_FULL_SCREEN_INTENT",
          "SYSTEM_ALERT_WINDOW", "RECEIVE_BOOT_COMPLETED", "VIBRATE", "WAKE_LOCK",
          "POST_NOTIFICATIONS", "SCHEDULE_EXACT_ALARM", "USE_EXACT_ALARM"]:
    if 'android.permission.%s"' % p not in m:
        m = m.replace("</manifest>", '    <uses-permission android:name="android.permission.%s"/>\n</manifest>' % p, 1)
# Remove duplicate declarations of permissions inserted by earlier versions of this generator.
for perm in ["FOREGROUND_SERVICE", "FOREGROUND_SERVICE_MEDIA_PLAYBACK", "USE_FULL_SCREEN_INTENT", "SYSTEM_ALERT_WINDOW", "RECEIVE_BOOT_COMPLETED", "VIBRATE", "WAKE_LOCK", "POST_NOTIFICATIONS", "SCHEDULE_EXACT_ALARM", "USE_EXACT_ALARM"]:
    pat = r'\s*<uses-permission\s+android:name="android\.permission\.' + re.escape(perm) + r'"\s*/>'
    matches = list(re.finditer(pat, m))
    if matches:
        first = matches[0].group(0)
        m = re.sub(pat, '', m)
        m = m.replace("</manifest>", first.strip() + "\n</manifest>", 1)
# Ensure receiver can reschedule after app update as well as reboot.
m = m.replace('<action android:name="android.intent.action.BOOT_COMPLETED"/></intent-filter></receiver>', '<action android:name="android.intent.action.BOOT_COMPLETED"/><action android:name="android.intent.action.MY_PACKAGE_REPLACED"/></intent-filter></receiver>')
open(MF, "w", encoding="utf-8").write(m)
print("native alarm files installed")

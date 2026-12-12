package dev.mournedd.rg28xx.home;

import android.content.Context;
import android.content.Intent;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileReader;
import java.io.FileWriter;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/**
 * Alpha.7: no root. Magisk was removed from the build, so this bridge only
 * uses normal Android APIs and world-readable system information. Actions
 * that genuinely require root (USB function switching, reboot/poweroff via
 * shell, System UI restart) were removed from the UI rather than left as
 * dead buttons.
 */
final class SystemBridge {
    interface StateCallback {
        void onState(String usbConfig);
    }

    interface ActionCallback {
        void onComplete(boolean success, String message);
    }

    private final Context context;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();

    SystemBridge(Context context) {
        this.context = context;
    }

    void refresh(StateCallback callback) {
        worker.execute(() -> {
            Result usb = execute(1200, "getprop", "sys.usb.config");
            String config = usb.output.trim();
            main.post(() -> callback.onState(config));
        });
    }

    /** Export diagnostics that are readable without root to app storage. */
    void exportDiagnostics(ActionCallback callback) {
        worker.execute(() -> {
            String message;
            boolean ok = false;
            try {
                File dir = context.getExternalFilesDir(null);
                if (dir == null) dir = context.getFilesDir();
                String stamp = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date());
                File out = new File(dir, "diagnostics-" + stamp + ".txt");
                try (FileWriter w = new FileWriter(out)) {
                    w.write("RG28XX AnberDroid diagnostics (alpha.7, no root)\n");
                    w.write("Generated: " + new Date() + "\n\n=== BUILD ===\n");
                    w.write("fingerprint: " + Build.FINGERPRINT + "\n");
                    w.write("model: " + Build.MODEL + "\n");
                    w.write("device: " + Build.DEVICE + "\n");
                    w.write("android: " + Build.VERSION.RELEASE + " (sdk " + Build.VERSION.SDK_INT + ")\n");
                    w.write("kernel: " + readFirstLine("/proc/version") + "\n");
                    w.write("uptime: " + readFirstLine("/proc/uptime") + "\n");
                    Intent battery = context.registerReceiver(null,
                            new android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED));
                    if (battery != null) {
                        int level = battery.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
                        int scale = battery.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
                        int status = battery.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
                        w.write("\n=== BATTERY (BatteryManager) ===\n");
                        w.write("level: " + level + "/" + scale + " status: " + status + "\n");
                    }
                    w.write("\n=== MEMINFO (first lines) ===\n");
                    w.write(readLines("/proc/meminfo", 6));
                    w.write("\n=== THERMAL ===\n");
                    for (int i = 0; i < 8; i++) {
                        String temp = readFirstLine("/sys/class/thermal/thermal_zone" + i + "/temp");
                        String type = readFirstLine("/sys/class/thermal/thermal_zone" + i + "/type");
                        if (temp != null) w.write("zone" + i + " " + type + ": " + temp + "\n");
                    }
                }
                ok = true;
                message = "Diagnostics saved: " + out.getName();
            } catch (Exception error) {
                message = "Diagnostics failed: " + error.getMessage();
            }
            String finalMessage = message;
            boolean finalOk = ok;
            main.post(() -> callback.onComplete(finalOk, finalMessage));
        });
    }

    void openAndroidSettings() {
        try {
            Intent intent = new Intent(Settings.ACTION_SETTINGS)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            context.startActivity(intent);
        } catch (Exception ignored) {
            // The launcher keeps running if a vendor image lacks Settings.
        }
    }

    /** Start the original Sprout/Andr36oid launcher as a fallback home. */
    boolean openOriginalHome() {
        try {
            Intent intent = new Intent(Intent.ACTION_MAIN)
                    .addCategory(Intent.CATEGORY_HOME)
                    .setClassName("org.andr36oid.launcher",
                            "games.indiegesindel.sproutlauncher.MainActivity")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            context.startActivity(intent);
            return true;
        } catch (Exception ignored) {
            return false;
        }
    }

    private static String readFirstLine(String path) {
        try (BufferedReader r = new BufferedReader(new FileReader(path))) {
            String line = r.readLine();
            return line == null ? "" : line.trim();
        } catch (Exception ignored) {
            return null;
        }
    }

    private static String readLines(String path, int max) {
        StringBuilder sb = new StringBuilder();
        try (BufferedReader r = new BufferedReader(new FileReader(path))) {
            String line;
            int n = 0;
            while ((line = r.readLine()) != null && n++ < max) sb.append(line).append('\n');
        } catch (Exception ignored) {
            // Best-effort diagnostics only.
        }
        return sb.toString();
    }

    private static Result execute(long timeoutMs, String... command) {
        Process process = null;
        try {
            process = new ProcessBuilder(command).redirectErrorStream(true).start();
            boolean finished = process.waitFor(timeoutMs, TimeUnit.MILLISECONDS);
            if (!finished) {
                process.destroyForcibly();
                return new Result(false, "");
            }
            StringBuilder output = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(
                    new java.io.InputStreamReader(process.getInputStream()))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    if (output.length() > 0) output.append('\n');
                    output.append(line);
                }
            }
            return new Result(process.exitValue() == 0, output.toString());
        } catch (Exception error) {
            return new Result(false, "");
        } finally {
            if (process != null) process.destroy();
        }
    }

    void shutdown() {
        worker.shutdownNow();
    }

    private static final class Result {
        final boolean ok;
        final String output;

        Result(boolean ok, String output) {
            this.ok = ok;
            this.output = output;
        }
    }
}

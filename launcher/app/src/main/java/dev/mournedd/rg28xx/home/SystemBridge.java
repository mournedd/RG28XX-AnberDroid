package dev.mournedd.rg28xx.home;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

final class SystemBridge {
    interface StateCallback {
        void onState(boolean rootAvailable, String usbConfig, boolean magiskInstalled);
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
            Result root = execute(1200, "/system/bin/sh", "-c", "command -v su");
            Result usb = execute(1200, "getprop", "sys.usb.config");
            boolean magisk = context.getPackageManager()
                    .getLaunchIntentForPackage("com.topjohnwu.magisk") != null;
            String config = usb.output.trim();
            main.post(() -> callback.onState(root.ok && !root.output.trim().isEmpty(), config, magisk));
        });
    }

    void toggleUsbNetwork(ActionCallback callback) {
        runRootAction("toggle", callback);
    }

    void recoveryAction(String action, ActionCallback callback) {
        runRootAction(action, callback);
    }

    private void runRootAction(String action, ActionCallback callback) {
        worker.execute(() -> {
            Result result = execute(15_000, "su", "-c",
                    "/vendor/bin/rg28xx-recovery.sh " + action);
            String message = result.output.trim();
            if (message.isEmpty()) {
                message = result.ok ? "Action complete" : "Magisk root is required";
            }
            String finalMessage = message;
            main.post(() -> callback.onComplete(result.ok, finalMessage));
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

    boolean openMagisk() {
        Intent launch = context.getPackageManager().getLaunchIntentForPackage("com.topjohnwu.magisk");
        if (launch != null) {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            context.startActivity(launch);
            return true;
        }
        try {
            context.startActivity(new Intent(Intent.ACTION_VIEW,
                    Uri.parse("https://github.com/topjohnwu/Magisk/releases"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (Exception ignored) {
            return false;
        }
        return true;
    }

    private static Result execute(long timeoutMs, String... command) {
        Process process = null;
        try {
            process = new ProcessBuilder(command).redirectErrorStream(true).start();
            boolean finished = process.waitFor(timeoutMs, TimeUnit.MILLISECONDS);
            if (!finished) {
                process.destroyForcibly();
                return new Result(false, "Action timed out");
            }
            StringBuilder output = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(process.getInputStream()))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    if (output.length() > 0) output.append('\n');
                    output.append(line);
                }
            }
            return new Result(process.exitValue() == 0, output.toString());
        } catch (Exception error) {
            return new Result(false, "Magisk root is required");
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

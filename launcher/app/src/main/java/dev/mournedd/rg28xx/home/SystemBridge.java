package dev.mournedd.rg28xx.home;

import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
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

    private volatile boolean closed;
    private final Context context;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();

    SystemBridge(Context context) {
        this.context = context;
    }

    void refresh(StateCallback callback) {
        worker.execute(() -> {
            Result root = execute(15_000, "su", "-c", "id -u");
            Result usb = execute(1200, "getprop", "sys.usb.config");
            boolean magisk = context.getPackageManager()
                    .getLaunchIntentForPackage("com.topjohnwu.magisk") != null;
            String config = usb.output.trim();
            main.post(() -> {
                if (!closed) callback.onState(root.ok && "0".equals(root.output.trim()), config, magisk);
            });
        });
    }

    void toggleUsbNetwork(ActionCallback callback) {
        runRootAction("toggle", callback);
    }

    void recoveryAction(String action, ActionCallback callback) {
        runRootAction(action, callback);
    }

    private void runRootAction(String action, ActionCallback callback) {
        switch (action) {
            case "toggle": case "reset-usb": case "boost": case "diagnostics":
            case "restart-ui": case "fallback-home": case "reboot": case "poweroff": break;
            default: callback.onComplete(false, "Unknown recovery action"); return;
        }
        worker.execute(() -> {
            Result result = execute(15_000, "su", "-c",
                    "/vendor/bin/rg28xx-recovery.sh " + action);
            String message = result.output.trim();
            if (message.isEmpty()) {
                message = result.ok ? "Action complete" : "Magisk root is required";
            }
            String finalMessage = message;
            main.post(() -> { if (!closed) callback.onComplete(result.ok, finalMessage); });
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
        Thread reader = null;
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        try {
            process = new ProcessBuilder(command).redirectErrorStream(true).start();
            final InputStream stream = process.getInputStream();
            // Drain while waiting: a full stdout pipe otherwise blocks the child
            // until the timeout. Keep draining after the capture limit is reached.
            reader = new Thread(() -> {
                try (InputStream input = stream) {
                    byte[] buffer = new byte[4096];
                    int count;
                    while ((count = input.read(buffer)) != -1) {
                        synchronized (output) {
                            int keep = Math.min(count, 65536 - output.size());
                            if (keep > 0) output.write(buffer, 0, keep);
                        }
                    }
                } catch (java.io.IOException ignored) {
                    // Closing the stream during shutdown unblocks the reader.
                }
            }, "rg28xx-command-output");
            reader.setDaemon(true);
            reader.start();
            if (!process.waitFor(timeoutMs, TimeUnit.MILLISECONDS)) {
                process.destroyForcibly();
                return new Result(false, "Action timed out");
            }
            reader.join(1000);
            synchronized (output) {
                return new Result(process.exitValue() == 0,
                        new String(output.toByteArray(), StandardCharsets.UTF_8));
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            return new Result(false, "Action cancelled");
        } catch (Exception error) {
            return new Result(false, "Unable to run command: " + error.getClass().getSimpleName());
        } finally {
            if (process != null) {
                process.destroyForcibly();
                try { process.getInputStream().close(); } catch (java.io.IOException ignored) { }
            }
            if (reader != null) reader.interrupt();
        }
    }

    void shutdown() {
        closed = true;
        main.removeCallbacksAndMessages(null);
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

package dev.mournedd.rg28xx.home;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.os.SystemClock;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.SoundEffectConstants;
import android.view.View;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

final class ConsoleHomeView extends View {
    private enum Screen { HOME, QUICK, RECOVERY }

    private static final float VW = 640f;
    private static final float VH = 480f;
    private static final int PAGE_SIZE = 8;
    private static final int COLUMNS = 4;

    private static final int BG = Color.rgb(5, 8, 23);
    private static final int PANEL = Color.rgb(13, 18, 39);
    private static final int PANEL_LIFT = Color.rgb(23, 30, 59);
    private static final int TEXT = Color.rgb(235, 242, 246);
    private static final int MUTED = Color.rgb(139, 153, 174);
    private static final int CYAN = Color.rgb(77, 211, 200);
    private static final int VIOLET = Color.rgb(142, 99, 213);
    private static final int GOOD = Color.rgb(112, 218, 152);

    private static final String[] QUICK_TITLES = {
            "USB NETWORK", "ANDROID SETTINGS", "MAGISK", "RECOVERY CENTER",
            "REFRESH LIBRARY", "ORIGINAL HOME"
    };
    private static final String[] QUICK_SUBTITLES = {
            "RNDIS + ADB over USB", "System and device controls", "Root manager and modules",
            "Diagnostics and repair", "Rescan installed apps", "Emergency launcher fallback"
    };
    private static final String[] RECOVERY_TITLES = {
            "EXPORT DIAGNOSTICS", "RESTART SYSTEM UI", "ORIGINAL HOME",
            "RESET USB / ADB", "REBOOT ANDROID", "POWER OFF"
    };
    private static final String[] RECOVERY_SUBTITLES = {
            "Save logs to shared storage", "Repair a frozen status layer",
            "Return to the upstream launcher", "Restore ADB-only USB mode",
            "Clean system restart", "Safe shutdown"
    };

    private final MainActivity activity;
    private final SystemBridge bridge;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.SUBPIXEL_TEXT_FLAG);
    private final Paint scanline = new Paint();
    private final RectF rect = new RectF();
    private final List<MainActivity.AppEntry> apps = new ArrayList<>();
    private final Map<String, Bitmap> iconCache = new HashMap<>();
    private final SimpleDateFormat clock = new SimpleDateFormat("HH:mm", Locale.getDefault());
    private final SimpleDateFormat date = new SimpleDateFormat("EEE, d MMM", Locale.getDefault());

    private Screen screen = Screen.HOME;
    private int selectedApp = 0;
    private int selectedAction = 0;
    private boolean rootAvailable;
    private boolean magiskInstalled;
    private String usbConfig = "checking";
    private String toast = "";
    private long toastUntil;
    private int armedAction = -1;
    private long armedUntil;

    ConsoleHomeView(MainActivity activity, SystemBridge bridge) {
        super(activity);
        this.activity = activity;
        this.bridge = bridge;
        setFocusable(true);
        setFocusableInTouchMode(true);
        setBackgroundColor(BG);
        scanline.setColor(Color.argb(10, 255, 255, 255));
        refreshSystemState();
    }

    void setApplications(List<MainActivity.AppEntry> entries) {
        apps.clear();
        apps.addAll(entries);
        iconCache.clear();
        if (selectedApp >= apps.size()) selectedApp = Math.max(0, apps.size() - 1);
        showToast(entries.size() + " apps ready");
        invalidate();
    }

    void refreshSystemState() {
        bridge.refresh((root, usb, magisk) -> {
            rootAvailable = root;
            usbConfig = usb.isEmpty() ? "unknown" : usb;
            magiskInstalled = magisk;
            invalidate();
        });
    }

    void returnHome() {
        screen = Screen.HOME;
        armedAction = -1;
        invalidate();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        float scale = Math.min(getWidth() / VW, getHeight() / VH);
        float left = (getWidth() - VW * scale) * 0.5f;
        float top = (getHeight() - VH * scale) * 0.5f;
        canvas.save();
        canvas.translate(left, top);
        canvas.scale(scale, scale);

        drawBackground(canvas);
        drawHeader(canvas);
        if (screen == Screen.HOME) {
            drawHome(canvas);
        } else {
            drawActionPanel(canvas, screen == Screen.RECOVERY);
        }
        drawFooter(canvas);
        drawToast(canvas);
        canvas.restore();

        postInvalidateOnAnimation();
    }

    private void drawBackground(Canvas canvas) {
        paint.setShader(new LinearGradient(0, 0, VW, VH,
                new int[]{Color.rgb(4, 7, 18), Color.rgb(7, 12, 31), Color.rgb(6, 8, 22)},
                null, Shader.TileMode.CLAMP));
        canvas.drawRect(0, 0, VW, VH, paint);
        paint.setShader(new RadialGradient(105, 95, 250,
                Color.argb(35, 40, 175, 180), Color.TRANSPARENT, Shader.TileMode.CLAMP));
        canvas.drawCircle(105, 95, 250, paint);
        paint.setShader(new RadialGradient(560, 380, 260,
                Color.argb(31, 116, 65, 190), Color.TRANSPARENT, Shader.TileMode.CLAMP));
        canvas.drawCircle(560, 380, 260, paint);
        paint.setShader(null);
        for (int y = 1; y < 480; y += 4) canvas.drawLine(0, y, 640, y, scanline);
    }

    private void drawHeader(Canvas canvas) {
        text(canvas, "RG28XX", 25, 31, 18, TEXT, true, Paint.Align.LEFT);
        text(canvas, "HOME", 99, 31, 11, CYAN, true, Paint.Align.LEFT);
        drawPill(canvas, 215, 14, rootAvailable ? "ROOT" : "STOCK", rootAvailable ? GOOD : MUTED);
        String usb = usbConfig.contains("rndis") ? "USB NET" : "USB";
        drawPill(canvas, 284, 14, usb, usbConfig.contains("rndis") ? CYAN : MUTED);
        if (magiskInstalled) drawPill(canvas, 358, 14, "MAGISK", VIOLET);
        Date now = new Date();
        text(canvas, clock.format(now), 614, 29, 20, TEXT, true, Paint.Align.RIGHT);
        text(canvas, date.format(now).toUpperCase(Locale.getDefault()), 614, 45, 9,
                MUTED, false, Paint.Align.RIGHT);
        paint.setColor(Color.argb(40, 255, 255, 255));
        canvas.drawRect(24, 58, 616, 59, paint);
    }

    private void drawHome(Canvas canvas) {
        int count = apps.size();
        int page = count == 0 ? 0 : selectedApp / PAGE_SIZE;
        int pageCount = Math.max(1, (count + PAGE_SIZE - 1) / PAGE_SIZE);
        int first = page * PAGE_SIZE;

        String title = count == 0 ? "NO APPS FOUND" : apps.get(selectedApp).label;
        text(canvas, title.toUpperCase(Locale.getDefault()), 27, 87, 15, TEXT,
                true, Paint.Align.LEFT);
        text(canvas, String.format(Locale.US, "%02d / %02d", Math.min(selectedApp + 1, count), count),
                613, 87, 10, MUTED, true, Paint.Align.RIGHT);

        for (int slot = 0; slot < PAGE_SIZE; slot++) {
            int index = first + slot;
            if (index >= count) break;
            int column = slot % COLUMNS;
            int row = slot / COLUMNS;
            float x = 26 + column * 151;
            float y = 102 + row * 136;
            drawAppCard(canvas, apps.get(index), x, y, index == selectedApp);
        }

        float dotStart = 320 - (pageCount * 8) * 0.5f;
        for (int i = 0; i < pageCount; i++) {
            paint.setColor(i == page ? CYAN : Color.rgb(54, 64, 88));
            canvas.drawRoundRect(dotStart + i * 16, 382, dotStart + i * 16 + (i == page ? 11 : 6),
                    386, 3, 3, paint);
        }
    }

    private void drawAppCard(Canvas canvas, MainActivity.AppEntry entry, float x, float y,
                             boolean selected) {
        float pulse = (float) (0.5 + 0.5 * Math.sin(SystemClock.uptimeMillis() / 320.0));
        if (selected) {
            paint.setColor(Color.argb(75 + (int) (25 * pulse), 77, 211, 200));
            rect.set(x - 4, y - 4, x + 139 + 4, y + 122 + 4);
            canvas.drawRoundRect(rect, 18, 18, paint);
        }
        paint.setColor(selected ? PANEL_LIFT : PANEL);
        rect.set(x, y, x + 139, y + 122);
        canvas.drawRoundRect(rect, 15, 15, paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(selected ? 2f : 1f);
        paint.setColor(selected ? CYAN : Color.argb(38, 255, 255, 255));
        canvas.drawRoundRect(rect, 15, 15, paint);
        paint.setStyle(Paint.Style.FILL);

        Bitmap icon = iconFor(entry);
        if (icon != null) {
            canvas.drawBitmap(icon, null, new RectF(x + 42, y + 17, x + 97, y + 72), paint);
        }
        String label = fit(entry.label, 116, 12);
        text(canvas, label, x + 69.5f, y + 96, 12, selected ? TEXT : Color.rgb(196, 205, 218),
                true, Paint.Align.CENTER);
        String packageHint = entry.packageName.contains("retroarch") ? "GAME CORE" : "APP";
        text(canvas, packageHint, x + 69.5f, y + 111, 8, selected ? CYAN : MUTED,
                false, Paint.Align.CENTER);
    }

    private Bitmap iconFor(MainActivity.AppEntry entry) {
        Bitmap cached = iconCache.get(entry.packageName + entry.label);
        if (cached != null) return cached;
        try {
            Bitmap bitmap = Bitmap.createBitmap(72, 72, Bitmap.Config.ARGB_8888);
            Canvas canvas = new Canvas(bitmap);
            Drawable drawable = entry.icon.mutate();
            drawable.setBounds(4, 4, 68, 68);
            drawable.draw(canvas);
            iconCache.put(entry.packageName + entry.label, bitmap);
            return bitmap;
        } catch (Exception ignored) {
            return null;
        }
    }

    private void drawActionPanel(Canvas canvas, boolean recovery) {
        String[] titles = recovery ? RECOVERY_TITLES : QUICK_TITLES;
        String[] subtitles = recovery ? RECOVERY_SUBTITLES : QUICK_SUBTITLES;
        paint.setColor(Color.argb(235, 9, 13, 29));
        rect.set(86, 68, 554, 402);
        canvas.drawRoundRect(rect, 20, 20, paint);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(1.5f);
        paint.setColor(recovery ? VIOLET : CYAN);
        canvas.drawRoundRect(rect, 20, 20, paint);
        paint.setStyle(Paint.Style.FILL);

        text(canvas, recovery ? "RECOVERY CENTER" : "QUICK PANEL", 111, 101, 18, TEXT,
                true, Paint.Align.LEFT);
        text(canvas, recovery ? "ROOT-AWARE REPAIR TOOLS" : "CONTROLLER-FIRST SYSTEM CONTROLS",
                111, 119, 9, recovery ? VIOLET : CYAN, true, Paint.Align.LEFT);

        for (int i = 0; i < titles.length; i++) {
            float y = 133 + i * 42;
            boolean selected = selectedAction == i;
            if (selected) {
                paint.setColor(recovery ? Color.rgb(40, 28, 65) : Color.rgb(19, 47, 57));
                canvas.drawRoundRect(103, y, 537, y + 37, 9, 9, paint);
                paint.setColor(recovery ? VIOLET : CYAN);
                canvas.drawRoundRect(103, y + 8, 107, y + 29, 2, 2, paint);
            }
            text(canvas, titles[i], 120, y + 16, 12, selected ? TEXT : Color.rgb(194, 204, 218),
                    true, Paint.Align.LEFT);
            text(canvas, subtitles[i], 120, y + 30, 8, MUTED, false, Paint.Align.LEFT);
            if (!recovery && i == 0) {
                String state = usbConfig.contains("rndis") ? "ON" : "OFF";
                text(canvas, state, 518, y + 23, 10, state.equals("ON") ? GOOD : MUTED,
                        true, Paint.Align.RIGHT);
            }
        }
    }

    private void drawFooter(Canvas canvas) {
        paint.setColor(Color.argb(160, 8, 11, 24));
        canvas.drawRoundRect(22, 420, 618, 463, 12, 12, paint);
        if (screen == Screen.HOME) {
            hint(canvas, 41, "A", "LAUNCH");
            hint(canvas, 153, "START", "QUICK PANEL");
            hint(canvas, 337, "L1/R1", "PAGE");
            hint(canvas, 493, "D-PAD", "MOVE");
        } else {
            hint(canvas, 41, "A", "SELECT");
            hint(canvas, 178, "B", "BACK");
            hint(canvas, 310, "D-PAD", "MOVE");
            hint(canvas, 493, "START", "CLOSE");
        }
    }

    private void hint(Canvas canvas, float x, String button, String label) {
        text(canvas, button, x, 438, 9, CYAN, true, Paint.Align.LEFT);
        text(canvas, label, x, 452, 8, MUTED, true, Paint.Align.LEFT);
    }

    private void drawPill(Canvas canvas, float x, float y, String label, int color) {
        paint.setTextSize(8);
        paint.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        float width = Math.max(48, paint.measureText(label) + 18);
        paint.setColor(Color.argb(50, Color.red(color), Color.green(color), Color.blue(color)));
        canvas.drawRoundRect(x, y, x + width, y + 23, 12, 12, paint);
        paint.setColor(color);
        canvas.drawCircle(x + 10, y + 11.5f, 2.5f, paint);
        text(canvas, label, x + 18, y + 15, 8, color, true, Paint.Align.LEFT);
    }

    private void drawToast(Canvas canvas) {
        if (toast.isEmpty() || SystemClock.uptimeMillis() > toastUntil) return;
        paint.setTextSize(10);
        paint.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        float width = Math.min(520, paint.measureText(toast) + 36);
        float left = (640 - width) * 0.5f;
        paint.setColor(Color.argb(245, 18, 25, 48));
        canvas.drawRoundRect(left, 390, left + width, 418, 14, 14, paint);
        text(canvas, fit(toast, width - 28, 10), 320, 408, 10, TEXT, true, Paint.Align.CENTER);
    }

    private void text(Canvas canvas, String value, float x, float y, float size, int color,
                      boolean bold, Paint.Align align) {
        paint.setShader(null);
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(color);
        paint.setTextSize(size);
        paint.setTextAlign(align);
        paint.setTypeface(Typeface.create("sans-serif", bold ? Typeface.BOLD : Typeface.NORMAL));
        canvas.drawText(value, x, y, paint);
    }

    private String fit(String value, float width, float size) {
        paint.setTextSize(size);
        paint.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        if (paint.measureText(value) <= width) return value;
        String ellipsis = "…";
        int end = value.length();
        while (end > 1 && paint.measureText(value.substring(0, end) + ellipsis) > width) end--;
        return value.substring(0, end) + ellipsis;
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (event.getRepeatCount() > 0 && event.getRepeatCount() % 2 != 0) return true;
        switch (keyCode) {
            case KeyEvent.KEYCODE_DPAD_LEFT:
                if (screen == Screen.HOME) moveApp(-1);
                return handled();
            case KeyEvent.KEYCODE_DPAD_RIGHT:
                if (screen == Screen.HOME) moveApp(1);
                return handled();
            case KeyEvent.KEYCODE_DPAD_UP:
                if (screen == Screen.HOME) moveApp(-COLUMNS); else moveAction(-1);
                return handled();
            case KeyEvent.KEYCODE_DPAD_DOWN:
                if (screen == Screen.HOME) moveApp(COLUMNS); else moveAction(1);
                return handled();
            case KeyEvent.KEYCODE_BUTTON_L1:
                if (screen == Screen.HOME) changePage(-1);
                return handled();
            case KeyEvent.KEYCODE_BUTTON_R1:
                if (screen == Screen.HOME) changePage(1);
                return handled();
            case KeyEvent.KEYCODE_DPAD_CENTER:
            case KeyEvent.KEYCODE_ENTER:
            case KeyEvent.KEYCODE_BUTTON_A:
                activate();
                return handled();
            case KeyEvent.KEYCODE_BACK:
            case KeyEvent.KEYCODE_BUTTON_B:
                goBack();
                return handled();
            case KeyEvent.KEYCODE_MENU:
            case KeyEvent.KEYCODE_BUTTON_START:
                toggleQuickPanel();
                return handled();
            default:
                return super.onKeyDown(keyCode, event);
        }
    }

    private boolean handled() {
        performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
        playSoundEffect(SoundEffectConstants.CLICK);
        invalidate();
        return true;
    }

    private void moveApp(int delta) {
        if (apps.isEmpty()) return;
        selectedApp = Math.max(0, Math.min(apps.size() - 1, selectedApp + delta));
    }

    private void changePage(int direction) {
        if (apps.isEmpty()) return;
        int pages = (apps.size() + PAGE_SIZE - 1) / PAGE_SIZE;
        int page = Math.max(0, Math.min(pages - 1, selectedApp / PAGE_SIZE + direction));
        selectedApp = Math.min(apps.size() - 1, page * PAGE_SIZE);
    }

    private void moveAction(int delta) {
        int count = screen == Screen.RECOVERY ? RECOVERY_TITLES.length : QUICK_TITLES.length;
        selectedAction = (selectedAction + delta + count) % count;
        armedAction = -1;
    }

    private void activate() {
        if (screen == Screen.HOME) {
            if (apps.isEmpty()) {
                showToast("No launchable apps installed");
                return;
            }
            try {
                activity.startActivity(apps.get(selectedApp).launchIntent);
            } catch (Exception error) {
                showToast("Unable to launch " + apps.get(selectedApp).label);
            }
            return;
        }
        if (screen == Screen.QUICK) activateQuick(); else activateRecovery();
    }

    private void activateQuick() {
        switch (selectedAction) {
            case 0:
                runRoot("toggle", "Switching USB network…");
                break;
            case 1:
                bridge.openAndroidSettings();
                break;
            case 2:
                if (!bridge.openMagisk()) showToast("Magisk Manager is not installed");
                break;
            case 3:
                screen = Screen.RECOVERY;
                selectedAction = 0;
                break;
            case 4:
                activity.loadApplications();
                showToast("Refreshing app library…");
                break;
            case 5:
                confirmThenRun("fallback-home", "Press A again for original home");
                break;
            default:
                break;
        }
    }

    private void activateRecovery() {
        switch (selectedAction) {
            case 0:
                runRoot("diagnostics", "Collecting diagnostics…");
                break;
            case 1:
                runRoot("restart-ui", "Restarting System UI…");
                break;
            case 2:
                confirmThenRun("fallback-home", "Press A again for original home");
                break;
            case 3:
                confirmThenRun("reset-usb", "Press A again to reset USB");
                break;
            case 4:
                confirmThenRun("reboot", "Press A again to reboot");
                break;
            case 5:
                confirmThenRun("poweroff", "Press A again to power off");
                break;
            default:
                break;
        }
    }

    private void confirmThenRun(String action, String prompt) {
        long now = SystemClock.uptimeMillis();
        if (armedAction != selectedAction || now > armedUntil) {
            armedAction = selectedAction;
            armedUntil = now + 3500;
            showToast(prompt);
            return;
        }
        armedAction = -1;
        runRoot(action, "Working…");
    }

    private void runRoot(String action, String pending) {
        showToast(rootAvailable ? pending : "Approve the Magisk root request");
        SystemBridge.ActionCallback callback = (success, message) -> {
            showToast(message);
            refreshSystemState();
        };
        if ("toggle".equals(action)) bridge.toggleUsbNetwork(callback);
        else bridge.recoveryAction(action, callback);
    }

    private void goBack() {
        armedAction = -1;
        if (screen == Screen.RECOVERY) {
            screen = Screen.QUICK;
            selectedAction = 0;
        } else if (screen == Screen.QUICK) {
            screen = Screen.HOME;
        }
    }

    private void toggleQuickPanel() {
        armedAction = -1;
        if (screen == Screen.HOME) {
            screen = Screen.QUICK;
            selectedAction = 0;
            refreshSystemState();
        } else {
            screen = Screen.HOME;
        }
    }

    private void showToast(String message) {
        toast = message == null ? "" : message.replace('\n', ' ');
        toastUntil = SystemClock.uptimeMillis() + 3200;
        invalidate();
    }
}

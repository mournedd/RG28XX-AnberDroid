package dev.mournedd.rg28xx.home;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    static final String PACKAGE_NAME = "dev.mournedd.rg28xx.home";

    static final class AppEntry {
        final String label;
        final String packageName;
        final Intent launchIntent;
        final android.graphics.drawable.Drawable icon;

        AppEntry(String label, String packageName, Intent launchIntent,
                 android.graphics.drawable.Drawable icon) {
            this.label = label;
            this.packageName = packageName;
            this.launchIntent = launchIntent;
            this.icon = icon;
        }
    }

    private final ExecutorService loader = Executors.newSingleThreadExecutor();
    private ConsoleHomeView homeView;
    private SystemBridge bridge;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        getWindow().setFlags(
                WindowManager.LayoutParams.FLAG_FULLSCREEN,
                WindowManager.LayoutParams.FLAG_FULLSCREEN);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        hideSystemUi();

        bridge = new SystemBridge(this);
        homeView = new ConsoleHomeView(this, bridge);
        setContentView(homeView);
        homeView.requestFocus();
        loadApplications();
    }

    @Override
    protected void onResume() {
        super.onResume();
        hideSystemUi();
        if (homeView != null) {
            homeView.returnHome();
            homeView.refreshSystemState();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (homeView != null) {
            homeView.returnHome();
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            hideSystemUi();
        }
    }

    private void hideSystemUi() {
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }

    void loadApplications() {
        loader.execute(() -> {
            PackageManager manager = getPackageManager();
            Intent query = new Intent(Intent.ACTION_MAIN);
            query.addCategory(Intent.CATEGORY_LAUNCHER);
            List<ResolveInfo> resolved = manager.queryIntentActivities(query, PackageManager.MATCH_ALL);
            List<AppEntry> entries = new ArrayList<>();
            Set<String> seen = new HashSet<>();

            for (ResolveInfo info : resolved) {
                if (info.activityInfo == null || PACKAGE_NAME.equals(info.activityInfo.packageName)) {
                    continue;
                }
                ComponentName component = new ComponentName(
                        info.activityInfo.packageName, info.activityInfo.name);
                String key = component.flattenToShortString();
                if (!seen.add(key)) {
                    continue;
                }
                Intent launch = new Intent(Intent.ACTION_MAIN)
                        .addCategory(Intent.CATEGORY_LAUNCHER)
                        .setComponent(component)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
                CharSequence label = info.loadLabel(manager);
                entries.add(new AppEntry(
                        label == null ? info.activityInfo.packageName : label.toString(),
                        info.activityInfo.packageName,
                        launch,
                        info.loadIcon(manager)));
            }

            entries.sort(Comparator
                    .comparingInt((AppEntry entry) -> priority(entry.packageName))
                    .thenComparing(entry -> entry.label.toLowerCase()));
            runOnUiThread(() -> homeView.setApplications(entries));
        });
    }

    private static int priority(String packageName) {
        String value = packageName.toLowerCase();
        if (value.contains("retroarch")) return 0;
        if (value.contains("daijisho") || value.contains("sprout")) return 1;
        if (value.contains("settings")) return 8;
        return 4;
    }

    @Override
    protected void onDestroy() {
        loader.shutdownNow();
        if (bridge != null) bridge.shutdown();
        super.onDestroy();
    }
}

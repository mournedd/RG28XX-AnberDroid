#!/system/bin/sh
marker=/data/local/tmp/rg28xx-home-v1.configured
component=org.andr36oid.launcher/games.indiegesindel.sproutlauncher.MainActivity
say() { log -t RG28_HOME "$*"; }
[ ! -f "$marker" ] || exit 0
attempt=0
while [ "$attempt" -lt 60 ]; do
    path="$(cmd package path org.andr36oid.launcher 2>/dev/null)"
    case "$path" in package:*) break;; esac
    attempt=$((attempt + 1))
    sleep 1
done
if cmd package set-home-activity --user 0 "$component" >/dev/null 2>&1; then
    am start --user 0 -n "$component" -a android.intent.action.MAIN -c android.intent.category.HOME >/dev/null 2>&1
    printf '%s\n' "$component" > "$marker"
    say "Default home configured: $component"
fi
exit 0

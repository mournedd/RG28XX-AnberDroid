#!/system/bin/sh
marker=/data/local/tmp/rg28xx-home-v2.configured
component=dev.mournedd.rg28xx.home/.MainActivity
say() { log -t RG28_HOME "$*"; }
[ ! -f "$marker" ] || exit 0
attempt=0
while [ "$attempt" -lt 60 ]; do
    path="$(timeout 10 cmd package path dev.mournedd.rg28xx.home 2>/dev/null)"
    case "$path" in package:*) break;; esac
    attempt=$((attempt + 1))
    sleep 1
done
[ "$attempt" -lt 60 ] || exit 1
if timeout 10 cmd package set-home-activity --user 0 "$component" >/dev/null 2>&1; then
    timeout 10 am start --user 0 -n "$component" -a android.intent.action.MAIN -c android.intent.category.HOME >/dev/null 2>&1 || exit 1
    printf '%s\n' "$component" > "$marker"
    say "Default home configured: $component"
fi
exit 0

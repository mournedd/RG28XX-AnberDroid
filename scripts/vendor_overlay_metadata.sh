#!/usr/bin/env bash
# Sourced by the image builder, which supplies set_selinux().
# Walk the supplied overlay instead of guessing which vendor paths it contains.
set_vendor_overlay_metadata() {
    local source_root="$1" vendor_root="$2"
    local source relative target
    if [ ! -d "$source_root" ] || [ ! -d "$vendor_root" ]; then
        echo "ERROR: source overlay and installed vendor directories must exist" >&2
        return 1
    fi
    while IFS= read -r -d '' source; do
        relative=${source#"$source_root"}
        target="$vendor_root$relative"
        if [ -L "$target" ] || [ ! -d "$target" ]; then
            echo "ERROR: installed overlay directory is missing or a symlink: $target" >&2
            return 1
        fi
        chown 0:0 "$target" || return
        chmod 0755 "$target" || return
    done < <(find "$source_root" -type d -print0)

    while IFS= read -r -d '' source; do
        relative=${source#"$source_root"/}
        target="$vendor_root/$relative"
        if [ -L "$target" ] || [ ! -f "$target" ]; then
            echo "ERROR: installed overlay file is missing or a symlink: $target" >&2
            return 1
        fi
        chown 0:0 "$target" || return
        case "$relative" in
            bin/*)
                chmod 0755 "$target" || return
                set_selinux u:object_r:vendor_file:s0 "$target" || return
                ;;
            *)
                chmod 0644 "$target" || return
                set_selinux u:object_r:vendor_configs_file:s0 "$target" || return
                ;;
        esac
    done < <(find "$source_root" -type f -print0)
}

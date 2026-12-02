# RG28XX Home

RG28XX Home is a native Android 11 launcher built specifically for a 640×480
controller-only handheld. It avoids web views, Compose, touch-only gestures and
background services. The interface is drawn with the Android Canvas API and has
no runtime library dependencies.

## Controls

- D-pad: move between applications or actions.
- A / D-pad center: launch or select.
- B: return to the previous panel.
- L1 / R1: change application page.
- Start / Menu: open or close the quick panel.

The quick panel exposes USB networking, Android Settings, Magisk Manager,
library refresh, the original Andr36oid launcher and the Recovery Center.
Root-only actions request access through Magisk when `su` is available; the
launcher itself is not pre-rooted and does not silently elevate privileges.

## Build

```sh
gradle -p launcher --no-daemon :app:assembleDebug :app:lintDebug
```

The image workflow installs the signed debug APK as a product application at
`/product/app/RG28XXHome/RG28XXHome.apk`. The public build intentionally uses a
development signature because this is an experimental full-image distribution,
not an app-store package. Future production APK updates should use a stable
maintainer-controlled signing key supplied through GitHub secrets.

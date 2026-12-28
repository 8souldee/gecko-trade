#!/usr/bin/env bash
set -euo pipefail

# Reproducible native APK build for Gecko Trade v9.8.0 (versionCode 23)
# Requires KEYSTORE_PATH and KEYSTORE_PASS_FILE outside Git (no secrets in repo).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SDK_ROOT="${ANDROID_SDK_ROOT:-/opt/android-sdk}"
BUILD_TOOLS="${SDK_ROOT}/build-tools/35.0.0"
PLATFORM_JAR="${SDK_ROOT}/platforms/android-34/android.jar"

KEYSTORE_PATH="${KEYSTORE_PATH:-$HOME/.android/gecko-v2-release.keystore}"
KEYSTORE_PASS_FILE="${KEYSTORE_PASS_FILE:-$HOME/.android/gecko-v2-release.pass}"
KEY_ALIAS="${KEY_ALIAS:-gecko}"

OUT_APK="${OUT_APK:-$REPO_ROOT/downloads/GeckoTrade-v9.9.0-fundamentals.apk}"
WORK="$SCRIPT_DIR/build"

if [[ ! -f "$KEYSTORE_PATH" || ! -f "$KEYSTORE_PASS_FILE" ]]; then
  echo "ERROR: Missing keystore or pass file outside repo." >&2
  echo "  KEYSTORE_PATH=$KEYSTORE_PATH" >&2
  exit 1
fi

rm -rf "$WORK"
mkdir -p "$WORK/gen" "$WORK/classes" "$WORK/assets" "$WORK/dex"

# 1. Stage Phase 6 PWA assets
for f in index.html styles.css app.js manifest.json sw.js icon.svg icon-192.png icon-512.png gecko_logo.png nse_master.js bse_master.js; do
  cp "$REPO_ROOT/frontend/$f" "$WORK/assets/$f"
done

# 2. Compile resources with aapt2
"$BUILD_TOOLS/aapt2" compile --dir "$SCRIPT_DIR/res" -o "$WORK/res.zip"

# 3. Link manifest, resources, and assets into unsigned base APK
"$BUILD_TOOLS/aapt2" link \
  -o "$WORK/base.apk" \
  -I "$PLATFORM_JAR" \
  --manifest "$SCRIPT_DIR/AndroidManifest.xml" \
  --java "$WORK/gen" \
  -A "$WORK/assets" \
  --auto-add-overlay \
  "$WORK/res.zip"

# 4. Compile Java sources (Java 8 bytecode compatible with d8/minSdk 24)
javac --release 8 -Xlint:deprecation -classpath "$PLATFORM_JAR" \
  -d "$WORK/classes" \
  "$SCRIPT_DIR/src/com/geckotrade/app/MainActivity.java" \
  "$WORK/gen/com/geckotrade/app/R.java"

# 5. Convert bytecode to classes.dex with d8
find "$WORK/classes" -name "*.class" | xargs "$BUILD_TOOLS/d8" --lib "$PLATFORM_JAR" --min-api 24 --output "$WORK/dex"

# 6. Inject classes.dex into APK zip cleanly
cp "$WORK/base.apk" "$WORK/unaligned.apk"
(cd "$WORK/dex" && zip -u -q "$WORK/unaligned.apk" classes.dex)

# 7. Align APK to 4-byte boundaries
"$BUILD_TOOLS/zipalign" -f -p 4 "$WORK/unaligned.apk" "$WORK/aligned.apk"

# 8. Sign APK with v1 + v2 + v3 schemes (password read from file, never echoed)
"$BUILD_TOOLS/apksigner" sign \
  --ks "$KEYSTORE_PATH" \
  --ks-key-alias "$KEY_ALIAS" \
  --ks-pass "file:$KEYSTORE_PASS_FILE" \
  --v1-signing-enabled true \
  --v2-signing-enabled true \
  --v3-signing-enabled true \
  --out "$OUT_APK" \
  "$WORK/aligned.apk"

# 9. Verify signature & alignment
"$BUILD_TOOLS/apksigner" verify --verbose --print-certs "$OUT_APK"
"$BUILD_TOOLS/zipalign" -c 4 "$OUT_APK"
ls -lh "$OUT_APK"

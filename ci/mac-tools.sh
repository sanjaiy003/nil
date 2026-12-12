#!/usr/bin/env bash
# Builds the helper programs a Mac copy of Nil carries inside itself, from their official source code:
#   tools/health/bin/smartctl   smartmontools (drive health)
#   tools/iphone/ideviceinfo, idevice_id   libimobiledevice (iPhones). macOS provides usbmuxd itself.
# Everything is linked statically (OpenSSL included), so the app needs nothing else on the Mac.
# Also writes dist/tools-health-darwin.zip and dist/tools-iphone-darwin.zip for Nil's updater.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
OUT="$ROOT/tools"
mkdir -p "$OUT/health/bin" "$OUT/iphone" "$ROOT/dist"
export MACOSX_DEPLOYMENT_TARGET=11.0
brew list autoconf automake libtool pkg-config openssl@3 >/dev/null 2>&1 || brew install autoconf automake libtool pkg-config openssl@3

# ---- smartmontools (latest release from the official GitHub project)
cd "$WORK"
AUTH=(); [ -n "${GH_TOKEN:-}" ] && AUTH=(-H "Authorization: Bearer $GH_TOKEN")   # GitHub limits anonymous API use
URL=$(curl -fsSL "${AUTH[@]}" https://api.github.com/repos/smartmontools/smartmontools/releases/latest | python3 -c 'import json,sys; print(next(a["browser_download_url"] for a in json.load(sys.stdin)["assets"] if a["name"].endswith(".tar.gz")))')
curl -fsSL "$URL" -o smart.tgz && tar xzf smart.tgz && cd smartmontools-*/
./configure --quiet --without-nvme-devicescan >/dev/null && make -j"$(sysctl -n hw.ncpu)" smartctl >/dev/null
cp smartctl "$OUT/health/bin/smartctl"
cd "$WORK"

# ---- libimobiledevice and what it needs, static
PREFIX="$WORK/prefix"; mkdir -p "$PREFIX/lib"
SSL="$(brew --prefix openssl@3)"
cp "$SSL/lib/libssl.a" "$SSL/lib/libcrypto.a" "$PREFIX/lib/"           # static OpenSSL only: no dylib to depend on
cp -R "$SSL/include" "$PREFIX/"
mkdir -p "$PREFIX/lib/pkgconfig"
cat > "$PREFIX/lib/pkgconfig/openssl.pc" <<PC
prefix=$PREFIX
Name: OpenSSL
Version: 3
Description: static
Libs: -L$PREFIX/lib -lssl -lcrypto
Cflags: -I$PREFIX/include
PC
cp "$PREFIX/lib/pkgconfig/openssl.pc" "$PREFIX/lib/pkgconfig/libssl.pc"
cp "$PREFIX/lib/pkgconfig/openssl.pc" "$PREFIX/lib/pkgconfig/libcrypto.pc"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" PKG_CONFIG="pkg-config --static"
for repo in libplist libimobiledevice-glue libusbmuxd libtatsu libimobiledevice; do
  git clone -q --depth 1 "https://github.com/libimobiledevice/$repo.git"
  (cd "$repo" && ./autogen.sh --quiet --prefix="$PREFIX" --enable-static --disable-shared --without-cython \
     --without-readline >/dev/null && make -j"$(sysctl -n hw.ncpu)" >/dev/null && make install >/dev/null)
done
cp "$PREFIX/bin/ideviceinfo" "$PREFIX/bin/idevice_id" "$OUT/iphone/"
if otool -L "$OUT/iphone/ideviceinfo" | tail -n +2 | grep -v -E "/usr/lib/|/System/"; then
  echo "ideviceinfo still needs a library that isn't part of macOS"; exit 1
fi

cd "$OUT" && zip -qr "$ROOT/dist/tools-health-darwin.zip" health/bin && zip -qr "$ROOT/dist/tools-iphone-darwin.zip" iphone
echo "Mac helper tools built: smartctl, ideviceinfo, idevice_id"

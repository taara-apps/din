#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs in an Ubuntu container where Din's deb is installed: makes one file of it and of
# everything it uses, down to the C library, so it also runs on systems older than this one.
# Only the graphics drivers come from the system it runs on (without them, GTK draws by itself).
#   appimage.sh OUTPUT
set -euo pipefail
here=$(dirname "$0"); out=$1; app=/tmp/AppDir; id=io.github.taara_apps.Din; lib=/usr/lib/x86_64-linux-gnu
RUNTIME=https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64
RUNTIME_SHA256=2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d
py=$(python3 -c 'import sys; print("python%d.%d" % sys.version_info[:2])')

mkdir -p $app/usr/{bin,share,lib/python3} $app/lib
cp -L /usr/bin/python3 $app/usr/bin/
cp -a /usr/lib/$py $app/usr/lib/
rm -rf $app/usr/lib/$py/{test,idlelib,tkinter,turtledemo,ensurepip,config-*,sitecustomize.py}
cp -a /usr/lib/python3/dist-packages $app/usr/lib/python3/
cp -a /usr/share/taara-din $app/usr/share/; mkdir -p $app/usr/lib/taara-din; cp -a /usr/lib/taara-din/. $app/usr/lib/taara-din/
find $app -name __pycache__ -prune -exec rm -rf {} +
mkdir -p $app/usr/share/{glib-2.0,icons,locale}
cp -a /usr/share/glib-2.0/schemas $app/usr/share/glib-2.0/
cp -a /usr/share/icons/{Adwaita,hicolor} $app/usr/share/icons/
for mo in /usr/share/locale/*/LC_MESSAGES/din.mo; do
    lang=$(basename "$(dirname "$(dirname "$mo")")"); mkdir -p "$app/usr/share/locale/$lang/LC_MESSAGES"
    cp "$mo" "$app/usr/share/locale/$lang/LC_MESSAGES/"  # GTK's own come from the system
done
mkdir -p $app/girepository-1.0 $app/gio
cp /usr/lib/girepository-1.0/*.typelib $lib/girepository-1.0/*.typelib $app/girepository-1.0/ 2>/dev/null || true
cp $lib/gio/modules/libgio{gnutls,openssl,gnomeproxy,libproxy}.so $app/gio/ 2>/dev/null || true  # secure connections
python3 "$here/appimage_libs.py" $app
cp "$here/AppRun" "$here/appimage_start.py" $app/; chmod 755 $app/AppRun
cp /usr/share/applications/$id.desktop /usr/share/icons/hicolor/scalable/apps/$id.svg $app/
sed -i "s/^Exec=taara-din/Exec=AppRun/; /^DBusActivatable/d" $app/$id.desktop
ln -s $id.svg $app/.DirIcon
mkdir -p $app/usr/share/metainfo; cp /usr/share/metainfo/$id.metainfo.xml $app/usr/share/metainfo/
mkdir -p $app/usr/share/doc  # the licences of what it brings
for d in /usr/share/doc/*/copyright; do install -Dm644 "$d" "$app/usr/share/doc/$(basename "$(dirname "$d")")/copyright"; done
"$app/libc/ld-linux-x86-64.so.2" --library-path $app/libc:$app/lib --argv0 $app/usr/bin/python3 $app/usr/bin/python3 -I -m compileall -q \
    --invalidation-mode unchecked-hash -s $app $app/usr/lib $app/usr/share/taara-din || true
chmod -R u+rwX,go+rX,go-w $app
curl -fsSL -o /tmp/runtime "$RUNTIME"; echo "$RUNTIME_SHA256  /tmp/runtime" | sha256sum -c --quiet
mksquashfs $app /tmp/din.squashfs -root-owned -noappend -comp zstd -Xcompression-level 19 -b 256K -quiet -no-progress
cat /tmp/runtime /tmp/din.squashfs >"$out"; chmod 755 "$out"

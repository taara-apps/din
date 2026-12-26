#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds the RPM and the deb in a Fedora container, the AppImage from the deb in an Ubuntu one,
# and the Flatpak, into dist/. Nothing is installed. A build that isn't a tagged release gets
# the date in its version.
#   tools/build-packages.sh [rpm-deb] [appimage] [flatpak]     (all, if none is given)
# Try them afterwards with tools/test-packages.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -gt 0 ] || set -- rpm-deb appimage flatpak
VERSION=$(sed -n "s/^  version: '\(.*\)',$/\1/p" meson.build)
grep -q "^VERSION = \"$VERSION\"$" src/din/__init__.py && grep -q "^version = \"$VERSION\"$" pyproject.toml ||
    { echo "The versions in meson.build, pyproject.toml and src/din/__init__.py differ." >&2; exit 1; }
DATE=
if [ "$(git describe --exact-match --tags 2>/dev/null)" != "v$VERSION" ] || ! git diff --quiet HEAD; then DATE=$(date +%Y%m%d); fi
FULL=$VERSION${DATE:++$DATE}
mkdir -p dist
work=$(mktemp -d -p "${TMPDIR:-/var/tmp}"); trap 'rm -rf "$work"' EXIT
git ls-files -z | grep -zvE '^(docs|tests|design|po/.*~)/' | tar --null -T - -cf "$work/source.tar"

rpm_deb() {
    podman build -q -t din-packages - <<'F' >/dev/null
FROM registry.fedoraproject.org/fedora:45
RUN dnf install -y --setopt=install_weak_deps=False meson gettext blueprint-compiler gtk4-devel libadwaita-devel \
    desktop-file-utils appstream rpm-build dpkg python3 python3-gobject findutils xz && dnf clean all
F
    podman run --rm --memory=3g --security-opt label=disable -v "$work:/work" -v "$PWD/dist:/dist" \
        -e VERSION="$VERSION" -e DATE="$DATE" -e FULL="$FULL" din-packages bash -euo pipefail -c '
mkdir /src && tar -xf /work/source.tar -C /src && cd /src
meson setup /build --prefix=/usr -Dvendordir=/usr/lib/taara-din >/tmp/log || { tail -30 /tmp/log; exit 1; }
meson compile -C /build >/tmp/log || { tail -30 /tmp/log; exit 1; }
meson test -C /build --no-rebuild --print-errorlogs | grep -E "OK|FAIL|Fail:|error"
DESTDIR=/tree meson install -C /build --no-rebuild >/tmp/log || { tail -30 /tmp/log; exit 1; }
rm -f /tree/usr/share/glib-2.0/schemas/gschemas.compiled /tree/usr/share/applications/mimeinfo.cache
find /tree -name icon-theme.cache -delete
python3 build-aux/packages/vendor.py build-aux/flatpak/io.github.taara_apps.Din.json /tree/usr/lib/taara-din
find /tree -name __pycache__ -prune -exec rm -rf {} +
install -Dm644 LICENSE /tree/usr/share/licenses/taara-din/LICENSE
find /tree -type d -exec chmod 755 {} +; find /tree -type f ! -path "*/bin/*" -exec chmod 644 {} +

( cd /tree; echo "%dir /usr/share/taara-din"; echo "%dir /usr/lib/taara-din"; echo "%license /usr/share/licenses/taara-din"
  find usr/share/taara-din/* usr/lib/taara-din/* -maxdepth 0 -printf "/%p\n"
  find usr -type f ! -path "usr/share/taara-din/*" ! -path "usr/lib/taara-din/*" ! -path "usr/share/licenses/*" -printf "/%p\n" ) |
  sed "s|^/\(usr/share/locale/\([^/]*\)/.*\)|%lang(\2) /\1|" >/tmp/files
rpmbuild -bb --quiet --define "din_version $VERSION${DATE:+^$DATE}" --define "din_tree /tree" --define "din_files /tmp/files" \
  --define "_rpmdir /tmp/rpm" build-aux/packages/taara-din.spec 2>/tmp/log || { tail -30 /tmp/log; exit 1; }
cp /tmp/rpm/*/*.rpm "/dist/taara-din-$FULL-x86_64.rpm"

mkdir -p /tree/usr/share/doc/taara-din /tree/DEBIAN
mv /tree/usr/share/licenses/taara-din/LICENSE /tree/usr/share/doc/taara-din/copyright; rm -r /tree/usr/share/licenses
install -Dm755 build-aux/packages/taara-din.rtupdate /tree/usr/share/python3/runtime.d/taara-din.rtupdate
install -m755 build-aux/packages/postinst build-aux/packages/prerm /tree/DEBIAN/
sed "s/@VERSION@/$FULL/; s/@ARCH@/amd64/; s/@SIZE@/$(du -sk /tree/usr | cut -f1)/" build-aux/packages/control.in >/tree/DEBIAN/control
( cd /tree; find usr -type f -exec md5sum {} + >DEBIAN/md5sums )
dpkg-deb --root-owner-group -Zxz --build /tree "/dist/taara-din-$FULL-x86_64.deb" >/dev/null'
}

appimage() {
    podman build -q -t din-appimage - <<'F' >/dev/null
FROM docker.io/library/ubuntu:26.04
RUN rm -f /etc/dpkg/dpkg.cfg.d/excludes && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    --no-install-recommends squashfs-tools curl ca-certificates glib-networking
F
    podman run --rm --memory=3g --security-opt label=disable -v "$PWD/dist:/dist" -v "$PWD/build-aux/packages:/aux:ro" \
        din-appimage bash -euo pipefail -c '
export DEBIAN_FRONTEND=noninteractive
{ apt-get update && apt-get install -y --no-install-recommends "/dist/taara-din-$1-x86_64.deb"; } >/tmp/log 2>&1 || { tail -30 /tmp/log; exit 1; }
bash /aux/appimage.sh "/dist/din-$1-x86_64.AppImage"' - "$FULL"
}

flatpak_bundle() {
    app=io.github.taara_apps.Din
    mkdir -p .flatpak "$work/src"; tar -xf "$work/source.tar" -C "$work/src"
    rm -rf .flatpak/build .flatpak/repo-dist  # on the same disk as state
    nice flatpak-builder --user --force-clean --disable-rofiles-fuse --state-dir=.flatpak/state --repo=.flatpak/repo-dist \
        .flatpak/build "$work/src/build-aux/flatpak/$app.json" >"$work/log" 2>&1 || { tail -30 "$work/log"; exit 1; }
    # Pictures whose address doesn't work yet are left out of the store page: push the tag first.
    zcat ".flatpak/build/files/share/app-info/xmls/$app.xml.gz" | grep -q "<image" ||
        echo "WARNING: the Flatpak's store page has no pictures. Push the tag v$VERSION, then build it again." >&2
    flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo .flatpak/repo-dist "dist/din-$FULL.flatpak" "$app"
}

for part; do case $part in rpm-deb) rpm_deb ;; appimage) appimage ;; flatpak) flatpak_bundle ;; *) sed -n '4,9p' "$0"; exit 2 ;; esac; done
ls -la dist

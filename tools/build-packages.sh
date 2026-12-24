#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds the RPM and the deb in a Fedora container, and the Flatpak, into dist/. Nothing is
# installed. A build that isn't a tagged release gets the date in its version.
#   tools/build-packages.sh [rpm-deb] [flatpak]     (both, if none is given)
# Try them afterwards with tools/test-packages.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -gt 0 ] || set -- rpm-deb flatpak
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
meson setup /build --prefix=/usr -Dvendordir=/usr/lib/din >/tmp/log || { tail -30 /tmp/log; exit 1; }
meson compile -C /build >/tmp/log || { tail -30 /tmp/log; exit 1; }
meson test -C /build --no-rebuild --print-errorlogs | grep -E "OK|FAIL|Fail:|error"
DESTDIR=/tree meson install -C /build --no-rebuild >/tmp/log || { tail -30 /tmp/log; exit 1; }
rm -f /tree/usr/share/glib-2.0/schemas/gschemas.compiled /tree/usr/share/applications/mimeinfo.cache
find /tree -name icon-theme.cache -delete
python3 build-aux/packages/vendor.py build-aux/flatpak/io.github.taara_apps.Din.json /tree/usr/lib/din
find /tree -name __pycache__ -prune -exec rm -rf {} +
install -Dm644 LICENSE /tree/usr/share/licenses/din/LICENSE
find /tree -type d -exec chmod 755 {} +; find /tree -type f ! -path "*/bin/*" -exec chmod 644 {} +

( cd /tree; echo "%dir /usr/share/din"; echo "%dir /usr/lib/din"; echo "%license /usr/share/licenses/din"
  find usr/share/din/* usr/lib/din/* -maxdepth 0 -printf "/%p\n"
  find usr -type f ! -path "usr/share/din/*" ! -path "usr/lib/din/*" ! -path "usr/share/licenses/*" -printf "/%p\n" ) |
  sed "s|^/\(usr/share/locale/\([^/]*\)/.*\)|%lang(\2) /\1|" >/tmp/files
rpmbuild -bb --quiet --define "din_version $VERSION${DATE:+^$DATE}" --define "din_tree /tree" --define "din_files /tmp/files" \
  --define "_rpmdir /tmp/rpm" build-aux/packages/din.spec 2>/tmp/log || { tail -30 /tmp/log; exit 1; }
cp /tmp/rpm/*/*.rpm "/dist/din-$FULL-x86_64.rpm"

mkdir -p /tree/usr/share/doc/din /tree/DEBIAN
mv /tree/usr/share/licenses/din/LICENSE /tree/usr/share/doc/din/copyright; rm -r /tree/usr/share/licenses
install -Dm755 build-aux/packages/din.rtupdate /tree/usr/share/python3/runtime.d/din.rtupdate
install -m755 build-aux/packages/postinst build-aux/packages/prerm /tree/DEBIAN/
sed "s/@VERSION@/$FULL/; s/@ARCH@/amd64/; s/@SIZE@/$(du -sk /tree/usr | cut -f1)/" build-aux/packages/control.in >/tree/DEBIAN/control
( cd /tree; find usr -type f -exec md5sum {} + >DEBIAN/md5sums )
dpkg-deb --root-owner-group -Zxz --build /tree "/dist/din-$FULL-x86_64.deb" >/dev/null'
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

for part; do case $part in rpm-deb) rpm_deb ;; flatpak) flatpak_bundle ;; *) sed -n '5,9p' "$0"; exit 2 ;; esac; done
ls -la dist

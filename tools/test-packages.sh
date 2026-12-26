#!/bin/bash
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Tries the packages in dist/ (from tools/build-packages.sh) on clean systems, in podman
# containers: installs with nothing optional, opens Din and its windows, asks as GNOME
# search does, looks at the log, and uninstalls. Pictures go to dist/shots/.
#   tools/test-packages.sh [system…]      images, `flatpak`, `refuses` (systems that are too old
#                                         must say so) or `appimage:IMAGE` (which runs on those
#                                         too); by default, all of them
set -uo pipefail
cd "$(dirname "$0")/.."
systems=("$@")
[ $# -gt 0 ] || systems=(registry.fedoraproject.org/fedora:{43,45} docker.io/library/ubuntu:26.04 docker.io/library/debian:{trixie,testing} flatpak refuses
    appimage:docker.io/library/{ubuntu:24.04,debian:bookworm,archlinux:latest} appimage:registry.fedoraproject.org/fedora:45
    appimage:registry.opensuse.org/opensuse/tumbleweed:latest)
mkdir -p dist/shots
session='
export XDG_RUNTIME_DIR=/tmp/run HOME=/tmp/home XDG_DATA_HOME=/tmp/home/.local/share; mkdir -p -m 700 /tmp/run /tmp/home; cd /tmp/home
dbus-run-session -- bash -c "
  weston --backend=headless --renderer=pixman --debug --width=1280 --height=860 --socket=wl >/tmp/weston.log 2>&1 ||
    weston --backend=headless-backend.so --width=1280 --height=860 --socket=wl >/tmp/weston.log 2>&1 &  # before weston 12
  sleep 3
  export WAYLAND_DISPLAY=wl GDK_BACKEND=wayland GSK_RENDERER=cairo GSETTINGS_BACKEND=keyfile
  dbus-update-activation-environment --all 2>/dev/null
  $PYTHON /aux/try-inside.py widgets; bad=\$?
  ${DRIVER:-python3} /aux/try-inside.py session $START && exit \$bad" 2>/tmp/session.log || { failed=1; tail -n 15 /tmp/session.log /tmp/din.log; }
'
inside='
log() { "$@" >/tmp/log 2>&1 || { tail -25 /tmp/log; echo "  FAIL $*"; exit 1; }; }
if command -v dnf >/dev/null; then
  add() { log dnf install -y --setopt=install_weak_deps=False "$@"; }
  again() { log dnf reinstall -y "$pkg"; }
  remove() { log dnf remove -y taara-din; }
  rm -f /etc/rpm/macros.image-language-conf  # leaves out translations
  echo keepcache=True >>/etc/dnf/dnf.conf
  pkg=$(ls -t /dist/taara-din-*.rpm | head -1); extra="weston dbus-daemon procps-ng"
else
  export DEBIAN_FRONTEND=noninteractive; rm -f /etc/apt/apt.conf.d/docker-clean /etc/dpkg/dpkg.cfg.d/excludes  # leaves out translations
  add() { log apt-get install -y --no-install-recommends "$@"; }
  again() { log apt-get install -y --reinstall "$pkg"; }
  remove() { log apt-get purge -y taara-din; }
  pkg=$(ls -t /dist/taara-din-*.deb | head -1); extra="weston dbus-daemon procps"
  log apt-get update
fi
add "$pkg"; echo "  ok   installs"
grep -iE "warn|error|fail" /tmp/log | grep -viE "liberror|debconf|apt-utils|policy-rc|invoke-rc" | head -5
export LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
again; echo "  ok   installs again over itself"
python3 /aux/try-inside.py files || failed=1
add $extra
START=taara-din PYTHON=python3'"$session"'
remove
left=$(find /usr /etc /var/lib -ipath "*taara_apps.din*" -o -path "/usr/*taara-din*" 2>/dev/null | grep -v "^/var/lib/\(dnf\|rpm\|apt\)" | head)
[ -z "$left" ] && echo "  ok   uninstalls without a trace" || { echo "  FAIL left behind: $left"; failed=1; }
exit ${failed:-0}'
try_flatpak() {  # the GNOME runtime comes from Flathub, and is kept for the next time
  echo flatpak
  podman run --rm --privileged --memory=1500m -v din-test-flatpak:/var/lib/flatpak -v din-test-fedora-45:/var/cache/libdnf5 \
    -e SYSTEM=flatpak -v "$PWD/dist:/dist:ro" -v "$PWD/dist/shots:/shots" -v "$PWD/build-aux/packages/try-inside.py:/aux/try-inside.py:ro" \
    registry.fedoraproject.org/fedora:45 bash -c '
app=io.github.taara_apps.Din
log() { "$@" >/tmp/log 2>&1 || { tail -n 25 /tmp/log; echo "  FAIL $*"; exit 1; }; }
echo keepcache=True >>/etc/dnf/dnf.conf
log dnf install -y --setopt=install_weak_deps=False flatpak python3-gobject weston dbus-daemon procps-ng
flatpak uninstall -y $app >/dev/null 2>&1
log flatpak install -y --noninteractive "$(ls -t /dist/din-*.flatpak | head -1)"; echo "  ok   installs"
export LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 XDG_DATA_DIRS=/var/lib/flatpak/exports/share:/usr/share
flatpak run --filesystem=/aux --command=python3 $app /aux/try-inside.py files || failed=1
START="flatpak run $app" PYTHON="flatpak run --filesystem=/aux --command=python3 $app"'"$session"'
log flatpak uninstall -y $app
[ -z "$(find /var/lib/flatpak/exports /var/lib/flatpak/app -name "*$app*" 2>/dev/null)" ] && echo "  ok   uninstalls without a trace" || { echo "  FAIL left behind"; failed=1; }
exit ${failed:-0}' 2>&1
}
try_appimage() {  # nothing is installed but a screen to show it on, and a way to look at it
  local system=$1 name out bad=0; name=$(tr ":/" "--" <<<"${system##*/}")
  out=$(podman run --rm --memory=1500m --device /dev/fuse --cap-add SYS_ADMIN --security-opt label=disable -e SYSTEM="appimage-$name" \
    -v "$PWD/dist:/dist:ro" -v "$PWD/dist/shots:/shots" -v "$PWD/build-aux/packages/try-inside.py:/aux/try-inside.py:ro" "$system" bash -c '
log() { "$@" >/tmp/log 2>&1 || { tail -n 25 /tmp/log; echo "  FAIL $*"; exit 1; } >&2; }
if command -v dnf; then log dnf install -y --setopt=install_weak_deps=False weston dbus-daemon procps-ng fuse3
elif command -v pacman; then log pacman -Sy --noconfirm weston dbus procps-ng fuse3
elif command -v zypper; then log zypper -n install --no-recommends weston libgbm1 dbus-1-daemon dbus-1-tools procps fuse3 dejavu-fonts tar
else export DEBIAN_FRONTEND=noninteractive; log apt-get update; log apt-get install -y --no-install-recommends weston dbus procps fuse3; fi >/dev/null
export LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 IMAGE="/opt/my apps/Din.AppImage"
mkdir -p "/opt/my apps"; cp "$(ls -t /dist/din-*.AppImage | head -1)" "$IMAGE"
cd /opt; log "$IMAGE" --appimage-extract
sed "s|\"\$here/appimage_start.py\"||; s|^here=.*|here=/opt/squashfs-root|" squashfs-root/AppRun >/opt/python; chmod +x /opt/python  # its Python, for the tests
/opt/python /aux/try-inside.py files || failed=1
printf "#!/bin/sh\nexec \"$IMAGE\" \"\$@\"\n" >/opt/din; chmod +x /opt/din
START=/opt/din PYTHON=/opt/python DRIVER=/opt/python'"$session"'
exit ${failed:-0}' 2>&1) || bad=1
  printf 'AppImage on %s\n%s\n' "$system" "$out"; return $bad
}
try_old() {
  echo "too old: Debian 12, Ubuntu 24.04"
  local bad=0 system out
  for system in debian:bookworm ubuntu:24.04; do
    out=$(podman run --rm --memory=1g -v "$PWD/dist:/dist:ro" --security-opt label=disable "docker.io/library/$system" bash -c '
      apt-get update >/dev/null; apt-get install -y "$(ls -t /dist/taara-din-*.deb | head -1)" 2>&1; ! dpkg -s taara-din >/dev/null 2>&1' 2>&1) &&
      echo "  ok   $system refuses: $(grep -m1 "Depends:" <<<"$out")" || { echo "  FAIL $system"; tail -n 5 <<<"$out"; bad=1; }
  done
  return $bad
}
try() {  # one system; its downloads are kept for the next time
  local system=$1 name out bad=0; name=$(tr ":/" "--" <<<"${system##*/}")
  case $system in
    flatpak) try_flatpak; return ;;
    refuses) try_old; return ;;
    appimage:*) try_appimage "${system#appimage:}"; return ;;
  esac
  case $system in *fedora*) cache=/var/cache/libdnf5 ;; *) cache=/var/cache/apt/archives ;; esac
  out=$(podman run --rm --memory=1500m -v "din-test-$name:$cache" --security-opt label=disable -e SYSTEM="$name" -v "$PWD/dist:/dist:ro" -v "$PWD/dist/shots:/shots" \
    -v "$PWD/build-aux/packages/try-inside.py:/aux/try-inside.py:ro" "$system" bash -c "$inside" 2>&1) || bad=1
  printf '%s\n%s\n' "$system" "$out"; return $bad
}
failed=0
for ((i = 0; i < ${#systems[@]}; i += 2)); do  # two at a time
  pids=(); for system in "${systems[@]:i:2}"; do try "$system" & pids+=($!); done
  for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
done
[ "$failed" = 0 ] && echo "The packages work." || { echo "Something needs a look." >&2; exit 1; }

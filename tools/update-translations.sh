#!/bin/sh
# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later
# Extracts translatable text into po/din.pot, merges it into po/<lang>.po,
# and compiles those into src/din/locale/<lang>/LC_MESSAGES/din.mo.
# Run after changing any user-visible text. Add languages to po/LINGUAS.
set -e
cd "$(dirname "$0")/.."
PY=$(find src/din -name '*.py' | sort)
UI=$(find src/din/ui -name '*.blp' | sort)
xgettext --from-code=UTF-8 --package-name=Din --add-comments=Translators \
    --keyword=_ --keyword=N_ --keyword=ngettext:1,2 --keyword=pgettext:1c,2 \
    -L Python -o po/din.pot $PY
xgettext --from-code=UTF-8 --join-existing -L C --keyword=_ --keyword=C_:1c,2 -o po/din.pot $UI
xgettext --from-code=UTF-8 --join-existing -o po/din.pot -L Desktop data/*.desktop.in
xgettext --from-code=UTF-8 --join-existing -o po/din.pot --its=/usr/share/gettext/its/metainfo.its \
    data/*.metainfo.xml.in
for lang in $(cat po/LINGUAS); do
    if [ -f "po/$lang.po" ]; then
        msgmerge --quiet --update --backup=none "po/$lang.po" po/din.pot
    else
        msginit --no-translator --locale="$lang" -i po/din.pot -o "po/$lang.po"
    fi
    mkdir -p "src/din/locale/$lang/LC_MESSAGES"
    msgfmt --check --statistics -o "src/din/locale/$lang/LC_MESSAGES/din.mo" "po/$lang.po"
done

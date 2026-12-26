# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

project('din',
  version: '2.1.0',
  license: 'GPL-3.0-or-later',
  meson_version: '>= 1.0.0',
)

base_id = 'io.github.taara_apps.Din'
profile = get_option('profile')
# Development builds install next to the released app, with their own data.
app_id = profile == 'development' ? base_id + '.Devel' : base_id
object_path = '/' + app_id.replace('.', '/')
gnome = import('gnome')
i18n = import('i18n')
python = import('python').find_installation('python3')

prefix = get_option('prefix')
bindir = prefix / get_option('bindir')
datadir = prefix / get_option('datadir')
localedir = prefix / get_option('localedir')
command = get_option('command')
pkgdatadir = datadir / command

subdir('src')
subdir('data')
subdir('po')

gnome.post_install(
  glib_compile_schemas: true,
  gtk_update_icon_cache: true,
  update_desktop_database: true,
)

# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

# The data files are written for the released app ID; development builds get
# io.github.taara_apps.Din.Devel instead (see the profile option).
ids = configuration_data()
ids.set('APP_ID', app_id)
ids.set('OBJECT_PATH', object_path)
ids.set('COMMAND', command)
ids.set('COMMAND_PATH', bindir / command)

desktop_file = i18n.merge_file(
  input: configure_file(input: base_id + '.desktop.in', output: app_id + '.desktop.in', configuration: ids),
  output: app_id + '.desktop',
  type: 'desktop',
  po_dir: '../po',
  install: true,
  install_dir: datadir / 'applications',
)

metainfo_file = i18n.merge_file(
  input: configure_file(input: base_id + '.metainfo.xml.in', output: app_id + '.metainfo.xml.in',
                        configuration: ids),
  output: app_id + '.metainfo.xml',
  po_dir: '../po',
  install: true,
  install_dir: datadir / 'metainfo',
)

# Lets GNOME start Din for Activities searches and notification buttons.
configure_file(
  input: base_id + '.service.in',
  output: app_id + '.service',
  configuration: ids,
  install: true,
  install_dir: datadir / 'dbus-1' / 'services',
)

configure_file(
  input: base_id + '.search-provider.ini.in',
  output: app_id + '.search-provider.ini',
  configuration: ids,
  install: true,
  install_dir: datadir / 'gnome-shell' / 'search-providers',
)
install_data(base_id + '.gschema.xml',
  install_dir: datadir / 'glib-2.0' / 'schemas',
)
# Development builds wear construction stripes, to tell them from a release.
install_data('../src/din/data' / (app_id == base_id ? 'icon.svg' : 'icon-devel.svg'),
  rename: app_id + '.svg',
  install_dir: datadir / 'icons' / 'hicolor' / 'scalable' / 'apps',
)
install_data('../src/din/data/icon-symbolic.svg',
  rename: app_id + '-symbolic.svg',
  install_dir: datadir / 'icons' / 'hicolor' / 'symbolic' / 'apps',
)

glib_compile_schemas = find_program('glib-compile-schemas', required: false)
if glib_compile_schemas.found()
  test('validate-schema', glib_compile_schemas,
    args: ['--strict', '--dry-run', meson.current_source_dir()])
endif
desktop_file_validate = find_program('desktop-file-validate', required: false)
if desktop_file_validate.found()
  test('validate-desktop', desktop_file_validate, args: [desktop_file])
endif
appstreamcli = find_program('appstreamcli', required: false)
if appstreamcli.found()
  # Errors fail; warnings are only shown.
  test('validate-metainfo', find_program('sh'), args: ['-c',
    'out=$("$1" validate --no-net --explain "$2" 2>&1); echo "$out"; ! echo "$out" | grep -q "^E:"',
    'validate', appstreamcli, metainfo_file])
endif

# Licences of bundled Python packages that leave theirs out.
install_data('licenses/pyluach.txt', install_dir: pkgdatadir / 'licenses')

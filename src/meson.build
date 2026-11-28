# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

# The Python package goes in the app's data folder; `din` in bindir starts it.
install_subdir('din',
  install_dir: pkgdatadir,
  exclude_directories: ['__pycache__', 'model/__pycache__', 'widgets/__pycache__', '.ruff_cache', 'locale', 'ui', 'icons'],
  exclude_files: ['data/din.gresource', 'data/gschemas.compiled', 'din.gresource.xml', 'style.css'],
)

# UI files, CSS and icons, compiled from source.
gnome.compile_resources('din', 'din/din.gresource.xml',
  source_dir: 'din',
  gresource_bundle: true,
  install: true,
  install_dir: pkgdatadir / 'din' / 'data',
)

launcher = configuration_data()
launcher.set('PYTHON', python.full_path())
launcher.set('PKGDATADIR', pkgdatadir)
launcher.set('LOCALEDIR', localedir)
launcher.set('APP_ID', app_id)
launcher.set('PROFILE', profile)
configure_file(
  input: 'din.in',
  output: 'din',
  configuration: launcher,
  install: true,
  install_dir: bindir,
  install_mode: 'rwxr-xr-x',
)

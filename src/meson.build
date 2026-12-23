# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

# The Python package goes in the app's data folder; `din` in bindir starts it.
install_subdir('din',
  install_dir: pkgdatadir,
  exclude_directories: ['__pycache__', 'model/__pycache__', 'widgets/__pycache__', '.ruff_cache', 'locale', 'ui', 'icons'],
  exclude_files: ['data/din.gresource', 'data/gschemas.compiled', 'din.gresource.xml',
    'style.css', 'style-dark.css', 'style-hc.css', 'taara.css', 'taara-dark.css'],
)

# UI files (compiled from Blueprint), CSS and icons.
subdir('din/ui')
gnome.compile_resources('din', 'din/din.gresource.xml',
  source_dir: [meson.current_build_dir() / 'din', 'din'],
  dependencies: blueprints,
  gresource_bundle: true,
  install: true,
  install_dir: pkgdatadir / 'din' / 'data',
)

# The `din` command, in its own folder (src/din is the Python package's build folder).
subdir('bin')

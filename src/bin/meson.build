# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

launcher = configuration_data()
launcher.set('PYTHON', python.full_path())
launcher.set('PKGDATADIR', pkgdatadir)
launcher.set('LOCALEDIR', localedir)
launcher.set('COMMAND', bindir / command)
launcher.set('VENDORDIR', get_option('vendordir'))
launcher.set('APP_ID', app_id)
launcher.set('PROFILE', profile)
configure_file(
  input: 'din.in',
  output: command,
  configuration: launcher,
  install: true,
  install_dir: bindir,
  install_mode: 'rwxr-xr-x',
)

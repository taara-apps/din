# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

# The UI is written in Blueprint; GTK reads the .ui files compiled from it.
blueprints = custom_target('blueprints',
  input: files(
    'editor.blp',
    'preferences.blp',
    'print-dialog.blp',
    'quick-add.blp',
    'search.blp',
    'task-dialog.blp',
    'window.blp',
  ),
  output: [
    'editor.ui',
    'preferences.ui',
    'print-dialog.ui',
    'quick-add.ui',
    'search.ui',
    'task-dialog.ui',
    'window.ui',
  ],
  command: [find_program('blueprint-compiler'), 'batch-compile', '@OUTDIR@', '@CURRENT_SOURCE_DIR@', '@INPUT@'],
)

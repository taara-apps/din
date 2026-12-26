# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Where this computer keeps the certificates it trusts."""

import os
import ssl

PLACES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/tls/certs/ca-bundle.crt",  # Fedora
    "/etc/ssl/ca-bundle.pem",  # openSUSE
)


def trusted_certificates() -> str | bool:
    """The system's, so that a certificate the person trusts for their own server works.
    True, if they aren't in a place Din knows: then those that came with Din."""
    for path in (ssl.get_default_verify_paths().cafile, *PLACES):
        if path and os.path.isfile(path):
            return path
    return True

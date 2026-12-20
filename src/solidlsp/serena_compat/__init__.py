# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Reimplemented stand-ins for the ``serena.util`` modules that solidlsp imports.

Upstream solidlsp (as shipped inside oraios/serena) imports three helpers from
the GPL-3.0-or-later ``serena.util`` package. To keep this standalone package
purely MIT, functionally equivalent implementations live here instead, and
solidlsp's import sites point at ``solidlsp.serena_compat``.

The modules mirror the upstream names:

- ``file_system``: ``match_path``
- ``text_utils``: ``LineType``, ``TextLine``, ``MatchedConsecutiveLines``
- ``dotnet``: ``DotNETUtil``
"""
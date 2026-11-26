"""The open citizen platform (``HOSTED_PARTICIPATION=open``).

Design and API: docs/architecture/citizen-platform.md and citizen-platform-api.md. Who builds
what: citizen-platform-implementation.md.

Shared modules, written in the foundation step. The packages import them and ask on #98 for a
change:

- ``policy``: the open-mode caller, authorization, admin permissions, recent sign-in;
- ``handles``: principal IDs to public handles;
- ``limits``: per-account quotas, counted the same way for refusals and for ``GET /me``;
- ``controls``: the administrators' pause switches.

Route modules, one owner each: ``accounts`` (package 1), ``participation`` (package 2),
``moderation`` and ``admin`` (package 3).
"""

from fastapi import FastAPI


def install_citizen_routes(app: FastAPI, settings, caller_dependency) -> None:
    from civiscope_api.citizen import accounts, admin, moderation, participation

    for module in (accounts, participation, moderation, admin):
        module.install(app, settings, caller_dependency)

"""Package 1: POST /me/registration, GET /me, POST /me/sessions/revoke, POST /me/close.

Empty in the foundation step. The routes come with the package that owns this file
(docs/architecture/citizen-platform-implementation.md).
"""

from fastapi import FastAPI


def install(app: FastAPI, settings, caller_dependency) -> None:
    """Install this package's routes. Called only with HOSTED_PARTICIPATION=open."""

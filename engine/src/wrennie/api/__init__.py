"""The HTTP API (``/api/v2``) the Wrennie app is built on."""

from .app import create_app

__all__ = ["create_app"]

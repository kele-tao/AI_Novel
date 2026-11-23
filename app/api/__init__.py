"""
API blueprint registry.  All business endpoints live under /api/v1.

A fresh Blueprint is built per application instance (Flask forbids adding url
rules to a blueprint that was already registered), so tests can create many apps.
"""
from __future__ import annotations

from flask import Blueprint


def register_all(parent: Blueprint | None = None) -> Blueprint:
    from . import (bible, chapters, config_api, events, imports, models_api,
                   plans, projects, share, tasks, usage)
    from .common import register_routes

    bp = Blueprint("api", __name__, url_prefix="/api/v1")
    for module in (projects, chapters, plans, bible, tasks, events, models_api,
                   usage, imports, share, config_api):
        register_routes(bp, module)
    if parent is not None:
        parent.register_blueprint(bp)
    return bp


__all__ = ["register_all"]

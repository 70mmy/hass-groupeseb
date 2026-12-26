"""Standalone client for the Tefal / Groupe SEB cloud API.

This package is self-contained so the Home Assistant integration needs no
external PyPI package beyond the AWS IoT SDK declared in ``manifest.json``.
"""

from .models import Appliance, CookingStatus, ShadowDocument

__all__ = ["Appliance", "CookingStatus", "ShadowDocument"]

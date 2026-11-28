"""Adaptadores de proveedores externos de datos públicos."""

from __future__ import annotations

from src.adapters.providers.registry import InMemoryProviderRegistry, create_default_registry

__all__ = [
    "InMemoryProviderRegistry",
    "create_default_registry",
]

"""Registro en memoria de proveedores de documentos y descubrimiento."""

from __future__ import annotations

from src.adapters.providers.joomla_dropfiles import JoomlaDropfilesDocumentProvider
from src.adapters.providers.muniportales import (
    MuniportalesDiscoveryProvider,
    MuniportalesDocumentProvider,
)
from src.adapters.providers.transparenciamunicipal import (
    TransparenciaMunicipalDiscoveryProvider,
    TransparenciaMunicipalDocumentProvider,
)
from src.domain.ports import DocumentProvider, EntityDiscoveryProvider


class InMemoryProviderRegistry:
    """Resuelve adaptadores de proveedores por su `provider_id`."""

    def __init__(self) -> None:
        self._doc_providers: dict[str, DocumentProvider] = {}
        self._discovery_providers: dict[str, EntityDiscoveryProvider] = {}

    def register_document_provider(self, provider: DocumentProvider) -> None:
        """Registra un proveedor de documentos."""
        self._doc_providers[provider.provider_id] = provider

    def register_discovery_provider(self, provider: EntityDiscoveryProvider) -> None:
        """Registra un proveedor de descubrimiento de entidades."""
        self._discovery_providers[provider.provider_id] = provider

    def get_document_provider(self, provider_id: str) -> DocumentProvider:
        """Devuelve el proveedor de documentos registrado o lanza `KeyError`."""
        if provider_id not in self._doc_providers:
            known = ", ".join(sorted(self._doc_providers))
            msg = f"Proveedor de documentos desconocido: {provider_id!r}. Registrados: {known}"
            raise KeyError(msg)
        return self._doc_providers[provider_id]

    def get_discovery_provider(self, provider_id: str) -> EntityDiscoveryProvider:
        """Devuelve el proveedor de descubrimiento registrado o lanza `KeyError`."""
        if provider_id not in self._discovery_providers:
            known = ", ".join(sorted(self._discovery_providers))
            msg = f"Proveedor de descubrimiento desconocido: {provider_id!r}. Registrados: {known}"
            raise KeyError(msg)
        return self._discovery_providers[provider_id]

    def list_document_providers(self) -> list[str]:
        """Lista los IDs de proveedores de documentos registrados."""
        return sorted(self._doc_providers)

    def list_discovery_providers(self) -> list[str]:
        """Lista los IDs de proveedores de descubrimiento registrados."""
        return sorted(self._discovery_providers)


def create_default_registry() -> InMemoryProviderRegistry:
    """Construye el registro con todos los proveedores soportados por defecto."""
    registry = InMemoryProviderRegistry()
    registry.register_document_provider(MuniportalesDocumentProvider())
    registry.register_discovery_provider(MuniportalesDiscoveryProvider())
    registry.register_document_provider(JoomlaDropfilesDocumentProvider())
    registry.register_document_provider(TransparenciaMunicipalDocumentProvider())
    registry.register_discovery_provider(TransparenciaMunicipalDiscoveryProvider())
    return registry

"""Caso de uso: descubrimiento y registro de entidades activas en un proveedor."""

from __future__ import annotations

from datetime import UTC, datetime

from src.domain.models import EntityProbeResult
from src.domain.ports import EntityRepository, ProviderRegistry


class DiscoverEntitiesUseCase:
    """Escanea entidades activas en un proveedor y opcionalmente las registra."""

    def __init__(
        self,
        provider_registry: ProviderRegistry,
        entity_repo: EntityRepository | None = None,
    ) -> None:
        self._registry = provider_registry
        self._entity_repo = entity_repo

    def execute(
        self,
        provider_id: str,
        register: bool = False,
    ) -> list[EntityProbeResult]:
        """Ejecuta el descubrimiento para `provider_id`."""
        discovery_provider = self._registry.get_discovery_provider(provider_id)
        results = discovery_provider.discover_entities()
        results.sort(key=lambda r: (not r.active, r.region, r.provider_key))

        if register:
            if self._entity_repo is None:
                msg = "Se requiere un EntityRepository para registrar entidades descubiertas."
                raise ValueError(msg)
            now = datetime.now(UTC).isoformat()
            for probe in results:
                if not probe.active:
                    continue
                entity = discovery_provider.build_entity(probe)
                self._entity_repo.upsert_entity(entity, now)
            self._entity_repo.commit()

        return results

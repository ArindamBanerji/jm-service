"""Tenant and key coordination against a product-owned store."""
from __future__ import annotations

from typing import Protocol


class TenantStore(Protocol):
    async def provision_tenant(self, email: str, zdr: bool, owner_key_hash: str) -> str: ...
    async def create_key(self, tenant_id: str, key_hash: str, role: str) -> str: ...
    async def revoke_key(self, tenant_id: str, key_id: str) -> bool: ...


async def create_tenant(store: TenantStore, email: str, zdr: bool, owner_key_hash: str) -> str:
    return await store.provision_tenant(email, zdr, owner_key_hash)


async def create_key(store: TenantStore, tenant_id: str, key_hash: str, role: str) -> str:
    return await store.create_key(tenant_id, key_hash, role)


async def revoke_key(store: TenantStore, tenant_id: str, key_id: str) -> bool:
    return await store.revoke_key(tenant_id, key_id)


class LifecycleStore(Protocol):
    """Optional lifecycle contract; each product owns its deletion policy and jobs."""
    async def suspend(self, tenant_id: str) -> None: ...
    async def delete(self, tenant_id: str) -> None: ...
    async def run_purge(self, tenant_id: str) -> bool: ...


async def suspend_tenant(store: LifecycleStore, tenant_id: str) -> None:
    await store.suspend(tenant_id)


async def delete_tenant(store: LifecycleStore, tenant_id: str) -> None:
    await store.delete(tenant_id)


async def run_purge(store: LifecycleStore, tenant_id: str) -> bool:
    return await store.run_purge(tenant_id)

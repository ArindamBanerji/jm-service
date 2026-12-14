"""Connector adapters and entity-resolution primitives for JM integrations.

The package deliberately has no network side effects.  Adapters can be run
against fixtures in tests and a future live adapter can implement the same
small :class:`ConnectorBase` contract.
"""

from .base import ConnectorBase
from .hubspot import HubSpotLiveAdapter, HubSpotMockAdapter
from .resolution import ResolutionPipeline
from .worker import ConnectorWorker

__all__ = ["ConnectorBase", "HubSpotLiveAdapter", "HubSpotMockAdapter", "ResolutionPipeline", "ConnectorWorker"]

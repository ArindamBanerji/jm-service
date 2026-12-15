"""Connector adapters and entity-resolution primitives for JM integrations.

The package deliberately has no network side effects.  Adapters can be run
against fixtures in tests and a future live adapter can implement the same
small :class:`ConnectorBase` contract.
"""

from .base import ConnectorBase
from .google_calendar import GoogleCalendarConnector
from .hubspot import HubSpotLiveAdapter, HubSpotMockAdapter
from .resolution import ResolutionPipeline
from .slack import SlackConnector
from .worker import ConnectorWorker

CONNECTOR_REGISTRY = {
    "hubspot": HubSpotMockAdapter,
    "google_calendar": GoogleCalendarConnector,
    "slack": SlackConnector,
}

__all__ = ["CONNECTOR_REGISTRY", "ConnectorBase", "GoogleCalendarConnector",
           "HubSpotLiveAdapter", "HubSpotMockAdapter", "ResolutionPipeline", "SlackConnector", "ConnectorWorker"]

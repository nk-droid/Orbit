"""Registry of workflow step adapters. Add a capability by registering an Adapter here."""
from .base import Adapter, OpSpec, StepResult, EFFECTS
from .browser import BrowserAdapter
from .others import CardsAdapter, DeviceAdapter, GoogleAdapter, RemindersAdapter

ADAPTERS: dict[str, Adapter] = {adapter.capability: adapter for adapter in (BrowserAdapter(), RemindersAdapter(), CardsAdapter(), DeviceAdapter(), GoogleAdapter())}
EXCLUDED = {"screen", "setup", "account"}  # never recorded, drafted or replayed

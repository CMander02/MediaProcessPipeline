"""Exercise the CLI's request construction without creating an unused network client."""

from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from app.cli.client import MppClient
from fastapi.testclient import TestClient


def cli_client(endpoint, **options) -> MppClient:
    """Use an existing FastAPI TestClient or send requests to a local handler."""
    if isinstance(endpoint, TestClient):

        def connect(**kwargs):
            return endpoint
    else:
        connect = partial(httpx.Client, transport=httpx.MockTransport(endpoint))
    with patch("app.cli.client.httpx", SimpleNamespace(Client=connect)):
        return MppClient(**options)

"""Base class and shared HTTP utilities for market fetchers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ..config import CompanyConfig, Settings
from ..models import FilingItem
from ..state import StateStore


def build_retry_session(headers: dict[str, str] | None = None) -> requests.Session:
    """Create a requests Session configured with safe HTTP retries."""
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    if headers:
        session.headers.update(headers)
    return session


class BaseFetcher(ABC):
    """Abstract base class for market announcement fetchers."""

    def __init__(self, settings: Settings, state: StateStore) -> None:
        self.settings = settings
        self.state = state

    @abstractmethod
    def fetch(
        self,
        company: CompanyConfig,
        start_date: date,
        end_date: date,
    ) -> list[FilingItem]:
        """Fetch all announcements/filings for `company` within [start_date, end_date]."""
        raise NotImplementedError

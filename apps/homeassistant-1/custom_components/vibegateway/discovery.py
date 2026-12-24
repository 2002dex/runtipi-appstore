"""Network discovery helper for VibeGateway hubs."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import ipaddress
import logging
import socket
from typing import Iterable

from aiohttp import ClientError, ClientSession

from .const import (
    API_PATH_PREFIX,
    DEFAULT_DISCOVERY_HOSTS,
    DEFAULT_DISCOVERY_PORTS,
    DEFAULT_HOST,
    SCAN_CONCURRENCY,
    SCAN_PROBE_TIMEOUT_S,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class DiscoveredGateway:
    """Represents a VibeGateway hub discovered on the network."""

    gateway_id: str
    base_url: str
    gateway_wifi_id: str | None = None
    gateway_version: str | None = None
    host: str = ""
    port: int = 80


def _is_truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False


def normalize_base_url(raw_url: str) -> str:
    """Normalize a user-entered host or URL into a full VibeGateway API base URL."""
    url = raw_url.strip().rstrip("/")
    if not url:
        return f"http://{DEFAULT_HOST}{API_PATH_PREFIX}"
    if not url.startswith(("http://", "https://")):
        url = f"http://{url}"
    if url.endswith("/api/server"):
        url = url[: -len("/server")]
    elif not url.endswith("/api"):
        if url.endswith("/vibegateway/web/index.php"):
            url = f"{url}/api"
        else:
            url = f"{url}{API_PATH_PREFIX}"
    return url.rstrip("/")


def _detect_local_subnets() -> list[str]:
    """Detect local IPv4 /24 subnets without external packages."""
    subnets: set[str] = set()
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, family=socket.AF_INET):
            ip_str = info[4][0]
            ip = ipaddress.IPv4Address(ip_str)
            if not ip.is_loopback and not ip.is_link_local:
                net = ipaddress.IPv4Network(f"{ip_str}/24", strict=False)
                subnets.add(str(net))
    except OSError:
        pass

    # Fallback probe socket to learn the default outbound interface IP
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip_str = sock.getsockname()[0]
            ip = ipaddress.IPv4Address(ip_str)
            if not ip.is_loopback and not ip.is_link_local:
                net = ipaddress.IPv4Network(f"{ip_str}/24", strict=False)
                subnets.add(str(net))
    except OSError:
        pass

    return sorted(subnets)


def _expand_hosts(
    extra_hosts: Iterable[str] | None = None,
    subnets: Iterable[str] | None = None,
    include_local_subnet: bool = True,
) -> list[str]:
    """Build deduplicated candidate host list preserving priority order."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(host: str) -> None:
        cleaned = host.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)

    for host in DEFAULT_DISCOVERY_HOSTS:
        _add(host)

    if extra_hosts:
        for raw in extra_hosts:
            for part in raw.split(","):
                _add(part)

    target_subnets: list[str] = list(subnets or [])
    if include_local_subnet and not target_subnets:
        target_subnets = _detect_local_subnets()

    for subnet_str in target_subnets:
        subnet_str = subnet_str.strip()
        if not subnet_str:
            continue
        try:
            network = ipaddress.IPv4Network(subnet_str, strict=False)
        except ValueError:
            _LOGGER.warning("Ignoring invalid scan subnet: %s", subnet_str)
            continue
        # Cap accidental huge CIDRs to avoid stalling the UI
        if network.num_addresses > 1024:
            _LOGGER.warning(
                "Subnet %s exceeds 1024 addresses; scanning skipped for safety",
                subnet_str,
            )
            continue
        for ip in network.hosts():
            _add(str(ip))

    return ordered


def _build_candidate_url(host: str, port: int) -> str:
    if port == 80:
        return f"http://{host}{API_PATH_PREFIX}"
    return f"http://{host}:{port}{API_PATH_PREFIX}"


async def _probe_gateway(
    session: ClientSession,
    semaphore: asyncio.Semaphore,
    host: str,
    port: int,
    timeout_s: float,
) -> DiscoveredGateway | None:
    base_url = _build_candidate_url(host, port)
    probe_url = f"{base_url}/server"
    async with semaphore:
        try:
            async with asyncio.timeout(timeout_s):
                async with session.get(
                    probe_url,
                    headers={"Accept": "application/json"},
                    ssl=False,
                ) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json(content_type=None)
        except (TimeoutError, ClientError, ValueError, OSError):
            return None

    if not isinstance(data, dict):
        return None
    if not _is_truthy(data.get("status")):
        return None
    gateway_id = data.get("gateway_id")
    if not gateway_id:
        return None

    return DiscoveredGateway(
        gateway_id=str(gateway_id),
        base_url=base_url,
        gateway_wifi_id=(
            str(data["gateway_wifi_id"]) if data.get("gateway_wifi_id") else None
        ),
        gateway_version=(
            str(data["gateway_version"]) if data.get("gateway_version") else None
        ),
        host=host,
        port=port,
    )


def _gateway_priority(gw: DiscoveredGateway) -> tuple[int, int, str]:
    """Prefer Docker DNS hostname 'vibegateway' over raw IPs, and port 80 over 8100."""
    is_default_dns = 0 if gw.host == DEFAULT_HOST else 1
    is_port_80 = 0 if gw.port == 80 else 1
    return (is_default_dns, is_port_80, gw.base_url)


async def async_scan_gateways(
    session: ClientSession,
    extra_hosts: Iterable[str] | None = None,
    subnets: Iterable[str] | None = None,
    ports: Iterable[int] = DEFAULT_DISCOVERY_PORTS,
    include_local_subnet: bool = True,
    timeout_s: float = SCAN_PROBE_TIMEOUT_S,
) -> list[DiscoveredGateway]:
    """Scan Docker DNS names and local subnet(s) for VibeGateway hubs."""
    hosts = _expand_hosts(
        extra_hosts=extra_hosts,
        subnets=subnets,
        include_local_subnet=include_local_subnet,
    )
    semaphore = asyncio.Semaphore(SCAN_CONCURRENCY)
    tasks = [
        _probe_gateway(session, semaphore, host, port, timeout_s)
        for host in hosts
        for port in ports
    ]
    results = await asyncio.gather(*tasks, return_exceptions=False)

    by_id: dict[str, DiscoveredGateway] = {}
    for found in results:
        if found is None:
            continue
        existing = by_id.get(found.gateway_id)
        if existing is None or _gateway_priority(found) < _gateway_priority(existing):
            by_id[found.gateway_id] = found

    return sorted(by_id.values(), key=_gateway_priority)

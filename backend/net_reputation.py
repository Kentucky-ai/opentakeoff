"""Is an address in a datacenter or hosting range? The public demo (sandbox.py) refuses new
sessions from them: a real visitor browses from a home, office or phone network.

The same list and lookup as the control plane's sign-up check (controlplane/app/abuse.py); the
tenant image does not ship the control plane, so it carries its own copy of the list
(data/datacenter_ranges.txt). tests/test_sandbox.py keeps the two files identical.
"""
from __future__ import annotations

import bisect
import ipaddress
from pathlib import Path

_ranges: dict | None = None


def _load() -> dict:
    ranges = {4: [], 6: []}
    for line in (Path(__file__).parent / "data/datacenter_ranges.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        net = ipaddress.ip_network(line.strip())
        ranges[net.version].append((int(net.network_address), int(net.broadcast_address)))
    # Merge overlaps; bisect then only needs the nearest starting interval.
    merged_by_version = {}
    for version, values in ranges.items():
        merged = []
        for first, last in sorted(values):
            if merged and first <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
            else:
                merged.append((first, last))
        merged_by_version[version] = merged
    return merged_by_version


def datacenter_ip(ip: str) -> bool:
    global _ranges
    if _ranges is None:
        _ranges = _load()
    try:
        addr = ipaddress.ip_address(ip)
        if addr.version == 6 and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
    except ValueError:
        return False
    n = int(addr)
    ranges = _ranges[addr.version]
    i = bisect.bisect_right(ranges, (n, 2 ** 128)) - 1
    return i >= 0 and n <= ranges[i][1]

# SPDX-License-Identifier: GPL-3.0-only
"""Windows HIDAPI transport for the vendor collections of Valve 1302 and 1304."""

import re


def collections(devices):
    """Group controller slots with their dock, without displaying USB serials."""
    candidates = []
    for row in devices:
        if row.get("vendor_id") != 0x28DE or row.get("usage_page") != 0xFF00:
            continue
        path = row["path"]
        product = row["product_id"]
        interface = row["interface_number"]
        match = re.search(rb"&mi_([0-9a-f]{2})", path.lower())
        if match:
            interface = int(match[1], 16)
        if product == 0x1304 and 2 <= interface <= 6:
            if row["usage"] != (2 if interface == 6 else 1):
                continue
        elif product == 0x1302 and interface in (-1, 0) and row["usage"] == 1:
            interface = 0
        else:
            continue
        candidates.append((path, interface, row.get("serial_number") or ""))
    # Ambiguous receivers without serials must not share a dock signal.
    unknown = [idx for _, idx, serial in candidates if not serial and idx]
    ambiguous = len(unknown) != len(set(unknown))
    for path, idx, serial in candidates:
        group = serial or (path if not idx or ambiguous else "puck")
        yield path, (bool(idx), group), idx


def discover():
    import hid

    return list(collections(hid.enumerate(0x28DE, 0)))


def connect(path):
    import hid

    device = hid.device()
    device.open_path(path)
    device.set_nonblocking(1)
    return device


def feature(device, request):
    if device.send_feature_report(bytes(request)) != len(request):
        return b""
    return bytes(device.get_feature_report(request[0], len(request)))


def receive(device):
    packet = bytes(device.read(128))
    if not packet:
        raise BlockingIOError
    # Windows pads the shorter status reports to the collection's maximum size.
    if packet[0] == 0x7B:
        return packet[:13]
    return packet

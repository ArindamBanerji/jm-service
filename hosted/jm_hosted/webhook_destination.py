"""Resolve callback destinations for registration and pinned HTTPS delivery."""
import ipaddress
import socket

import httpx


def public_destination(url: str) -> tuple[httpx.URL, str]:
    if any(ord(char) < 33 or char == "\\" for char in url):
        raise ValueError("Invalid webhook URL")
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise ValueError("Invalid webhook URL") from exc
    if target.scheme != "https" or not target.host or target.userinfo or target.fragment:
        raise ValueError("Webhook URL must be a public HTTPS URL")
    records = socket.getaddrinfo(target.raw_host.decode("ascii"), target.port or 443,
                                 type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(str(record[4][0])) for record in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
        raise ValueError("Webhook destination must be public")
    return target, str(addresses[0])

#!/usr/bin/env python3
"""Read-only preflight for the Pi-hole tools-network DNS migration."""
import argparse
import ipaddress as ip
import json
import subprocess

OVERLAY = "compose.pihole-tailnet-dns.yml"


class PreflightError(ValueError):
    """User-safe validation failure without raw environment values."""


def fail(message):
    raise PreflightError(message)


def private_address(value, *, loopback=False):
    addr = ip.IPv4Address(value)
    if addr.is_unspecified or addr.is_multicast or not addr.is_private or (loopback and not addr.is_loopback):
        fail("DNS must stay on a private host address; web must stay loopback")
    return addr


def routes(value):
    result = []
    for piece in value.split(",") if value else []:
        result.append(ip.ip_network(piece, strict=True))
    if len(set(result)) != len(result):
        fail("duplicate route")
    return result


def env(service, key):
    return service.get("environment", {}).get(key, "") or ""


def ports(service):
    records = []
    for p in service.get("ports", []):
        rows = (p.get("host_ip", "0.0.0.0"), int(p["target"]), str(p.get("published", "")), p["protocol"])
        records.append(rows)
    return sorted(records)


def rendered(base, target, retire=()):
    old, new = base["services"], target["services"]
    old_dns, new_dns = old["pihole"], new["pihole"]
    old_ts, new_ts = old["tailscale"], new["tailscale"]
    network = target["networks"]["tools"]
    pools = [v for v in network["ipam"]["config"] if ip.ip_network(v["subnet"]).version == 4]
    if len(pools) != 1 or network != base["networks"]["tools"]:
        fail("expected one unchanged tools IPv4 pool")
    pool = ip.IPv4Network(pools[0]["subnet"])
    gateway = ip.IPv4Address(pools[0].get("gateway") or (pool.network_address + 1))
    addr = private_address(new_dns["networks"]["tools"]["ipv4_address"])
    if addr not in pool or addr in (pool.network_address, pool.broadcast_address, gateway):
        fail("Pi-hole tools IP is outside the usable subnet or reserved")
    if new_dns["networks"]["dns"] != old_dns["networks"]["dns"] or set(new_dns["networks"]) != {"dns", "tools"}:
        fail("Pi-hole DNS-network endpoint changed")
    if new_ts["networks"] != old_ts["networks"] or "dns" in new_ts["networks"] or "tools" not in new_ts["networks"]:
        fail("Tailscale must retain the tools network without joining private DNS")
    if target["networks"]["dns"] != base["networks"]["dns"] or new["unbound"] != old["unbound"]:
        fail("private DNS bridge or Unbound changed")
    if old_dns.get("environment") != new_dns.get("environment") or old_dns.get("volumes") != new_dns.get("volumes"):
        fail("Pi-hole environment or data mount changed")
    if ports(new_dns) != ports(old_dns) or ports(new_ts) != ports(old_ts):
        fail("published ports changed")
    published = ports(new_dns)
    expected = {(53, "53", "tcp"), (53, "53", "udp"), (80, "8053", "tcp")}
    if len(published) != 3 or {(target, port, protocol) for _, target, port, protocol in published} != expected:
        fail("expected exactly DNS 53 UDP/TCP and loopback web 8053")
    if len({host for host, port, _, _ in published if port == 53}) != 1:
        fail("UDP and TCP DNS must share the existing host bind")
    for host, port, _, _ in published:
        private_address(host, loopback=(port == 80))
    route = ip.IPv4Network(f"{addr}/32")
    want = routes(env(new_ts, "TS_ROUTES"))
    if not want or want[0] != route:
        fail("advertised first route must be Pi-hole static tools IP /32")
    if any(x.version == 4 and x.overlaps(pool) for x in want[1:]):
        fail("additional routes must not overlap tools bridge")
    lost = set(routes(env(old_ts, "TS_ROUTES"))) - set(want)
    retired = {ip.ip_network(r, strict=True) for r in retire}
    if not lost <= retired or route in retired:
        fail("prior configured route would be dropped without recorded review")
    reserved = pools[0].get("aux_addresses") or {}
    if addr in {ip.IPv4Address(v) for v in reserved.values()}:
        fail("candidate collides with a reserved tools address")
    return network["name"], pool, addr, set(want), retired


def snapshots(name, pool, addr, net, host_route, pihole=None):
    if net["Name"] != name or net["Driver"] != "bridge":
        fail("running tools network does not match rendered bridge")
    v4 = [cfg for cfg in net["IPAM"]["Config"] if ip.ip_network(cfg["Subnet"]).version == 4]
    if len(v4) != 1 or ip.IPv4Network(v4[0]["Subnet"]) != pool:
        fail("running tools subnet does not match rendered subnet")
    reserved = v4[0].get("AuxiliaryAddresses") or {}
    if addr == ip.IPv4Address(v4[0]["Gateway"]) or addr in {ip.IPv4Address(v) for v in reserved.values()}:
        fail("candidate collides with bridge gateway or reserved address")
    for cid, entry in (net.get("Containers") or {}).items():
        value = entry.get("IPv4Address")
        if value and ip.IPv4Interface(value).ip == addr and cid != pihole:
            fail("candidate tools IP is occupied by another endpoint")
    bridge = (net.get("Options") or {}).get("com.docker.network.bridge.name") or "br-" + net["Id"][:12]
    if len(host_route) != 1 or host_route[0].get("dev") != bridge or host_route[0].get("gateway"):
        fail("host route to candidate is not directly via the intended tools bridge")


def read(*cmd):
    output = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if output.returncode:
        fail(f"{cmd[0]} read-only inspection failed; verify access and the running deployment locally")
    return json.loads(output.stdout)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--config-only", action="store_true", help="validate rendered config only; no collision check")
    cli.add_argument("--retire", action="append", default=[], help="previous CIDR approved for removal; repeat as needed")
    args = cli.parse_args()
    try:
        cmd = ["docker", "compose", "-f", "compose.yaml"]
        base = read(*cmd, "config", "--format", "json")
        target = read(*cmd, "-f", OVERLAY, "config", "--format", "json")
        name, pool, addr, wanted, retired = rendered(base, target, args.retire)
        if args.config_only:
            print("Compose DNS topology validated; live collision and policy checks not performed.")
            return
        pihole = read("docker", "container", "inspect", base["services"]["pihole"]["container_name"])[0]
        ts = read("docker", "container", "inspect", base["services"]["tailscale"]["container_name"])[0]
        if any(not x.get("State", {}).get("Running") for x in (pihole, ts)):
            fail("expected running Pi-hole and Tailscale")
        if any(name not in x.get("NetworkSettings", {}).get("Networks", {}) for x in (pihole, ts)):
            fail("running Pi-hole and Tailscale must both use the intended tools network")
        current = [v.partition("=")[2] for v in ts["Config"]["Env"] if v.startswith("TS_ROUTES=")]
        if len(current) != 1 or not (set(routes(current[0])) - wanted) <= retired:
            fail("running Tailscale has an unexpected route; compare and account for it locally")
        live = read("docker", "network", "inspect", name)[0]
        host = read("ip", "-json", "route", "get", str(addr))
        snapshots(name, pool, addr, live, host, pihole["Id"])
        print("Compose bindings and current tools bridge collision/route checks passed; tailnet policy still needs verification.")
    except (ValueError, KeyError, OSError, TypeError, IndexError):
        # Do not print config/environment values or actual LAN/tailnet data.
        raise

if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, IndexError) as exc:
        # Validation errors below use static messages. Parse/type exceptions
        # may include a real operator address: do not echo their details.
        if isinstance(exc, PreflightError):
            raise SystemExit("Refused: " + str(exc)) from None
        raise SystemExit("Refused: invalid preflight input or inspection response") from None

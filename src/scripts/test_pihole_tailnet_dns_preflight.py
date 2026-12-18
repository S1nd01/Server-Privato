from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from pihole_tailnet_dns_preflight import rendered, snapshots, PreflightError, OVERLAY

ROOT = Path(__file__).resolve().parents[2]


class ComposeDNS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {**os.environ, "DATA_DIR": "/tmp/never-mount-ci",
               "PIHOLE_DNS_BIND": "192.168.99.53", "PIHOLE_WEB_BIND": "127.0.0.1",
               "PIHOLE_TOOLS_IPV4": "10.89.16.30",
               "TS_ROUTES": "192.168.99.99/32,192.168.98.0/24",
               "TS_DNS_EXTRA_ROUTES": ",192.168.98.0/24"}
        for k in re.findall(r"\$\{([A-Za-z0-9_]+):?\?", (ROOT / "compose.yaml").read_text()):
            env.setdefault(k, "ci-placeholder")
        cmd = ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yaml"]
        def config(c):
            return json.loads(subprocess.check_output([*c,"config","--format","json"], cwd=ROOT, env=env))
        cls.base = config(cmd)
        cls.target = config(cmd + ["-f",OVERLAY])
        cls.retired = ("192.168.99.99/32",)
        cls.name, cls.pool, cls.addr, *_ = rendered(cls.base,cls.target,cls.retired)

    def test_compose_and_drop_review(self):
        with self.assertRaises(PreflightError):
            rendered(self.base, self.target)
        self.assertEqual(str(self.addr), "10.89.16.30")
        self.assertEqual(self.target["services"]["tailscale"]["environment"]["TS_ROUTES"],
                         "10.89.16.30/32,192.168.98.0/24")
        for change in ("gateway", "stale_route", "route_overlap", "pihole_web", "private_network"):
            wrong = deepcopy(self.target)
            p, ts = (wrong["services"][k] for k in ("pihole","tailscale"))
            if change == "gateway":
                p["networks"]["tools"]["ipv4_address"] = "10.89.16.1"
            elif change == "stale_route":
                ts["environment"]["TS_ROUTES"] = "192.168.99.99/32"
            elif change == "route_overlap":
                ts["environment"]["TS_ROUTES"] += ",10.89.16.0/27"
            elif change == "pihole_web":
                next(x for x in p["ports"] if x["target"] == 80)["host_ip"] = "0.0.0.0"
            else:
                ts["networks"]["dns"] = None
            with self.subTest(change=change), self.assertRaises(PreflightError):
                rendered(self.base, wrong, self.retired)

    def test_tools_collision_and_host_route(self):
        nid = "123456789abc" + "0"*52
        net = {"Name":self.name, "Id":nid, "Driver":"bridge",
               "IPAM":{"Config":[{"Subnet":str(self.pool),"Gateway":"10.89.16.1"}]},
               "Containers":{"pihole-id":{"IPv4Address":"10.89.16.30/27"}}}
        route = [{"dev": "br-123456789abc"}]
        snapshots(self.name, self.pool, self.addr, net, route, "pihole-id")
        with self.assertRaises(PreflightError):
            snapshots(self.name, self.pool, self.addr, net, route, "other-id")
        with self.assertRaises(PreflightError):
            snapshots(self.name, self.pool, self.addr, net, [{"dev":"eth0"}], "pihole-id")
        net["IPAM"]["Config"][0]["AuxiliaryAddresses"] = {"reserved":"10.89.16.30"}
        with self.assertRaises(PreflightError):
            snapshots(self.name, self.pool, self.addr, net, route, "pihole-id")


if __name__ == "__main__":
    unittest.main()

"""Lint a local ingress evidence manifest. This is not a tailnet policy evaluator."""
import argparse
import json
import re
from urllib.parse import urlsplit

ROLES = {"owner", "viewer", "ungranted", "outside-tailnet"}
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def exact_host(value):
    labels = value.split(".")
    return len(labels) >= 3 and len(value) <= 253 and all(DNS_LABEL.fullmatch(s) for s in labels)


def validate(config):
    if set(config) != {"origins", "tls_validated", "funnel", "test_matrix", "network_evidence"}:
        raise ValueError("unexpected or incomplete manifest")
    hosts = set()
    if set(config["origins"]) != {"homarr", "controls"}:
        raise ValueError("two exact origins required")
    for value in config["origins"].values():
        origin = urlsplit(value)
        host = origin.hostname or ""
        if origin.scheme != "https" or not exact_host(host) or value != f"https://{host}":
            raise ValueError("exact HTTPS host on default port required")
        hosts.add(host)
    if len(hosts) != 2 or config["tls_validated"] is not True or config["funnel"] is not False:
        raise ValueError("distinct validated TLS hosts and no Funnel required")
    expected_network = {"authoritative_grants_tests", "legacy_acl_review", "listen_audit",
                        "docker_publish_audit", "network_membership_audit", "route_allowlist_review"}
    evidence = config["network_evidence"]
    if set(evidence) != expected_network or any(evidence[k] is not True for k in expected_network):
        raise ValueError("network evidence incomplete")
    matrix = config["test_matrix"]
    if set(matrix) != ROLES:
        raise ValueError("all four peer contexts must be evidenced")
    for role, entries in matrix.items():
        valid = role in {"owner", "viewer"}
        expected = {
            "entry": "allow" if valid else "deny",
            "admin_route": "allow" if role == "owner" else "deny",
            "unlisted_route": "deny",
            "wrong_host": "deny",
            "wrong_port": "deny",
            "direct_origin": "deny",
        }
        if entries != expected:
            raise ValueError(f"incomplete or unexpected result for {role}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    args = parser.parse_args()
    try:
        with open(args.manifest, encoding="utf-8") as f:
            validate(json.load(f))
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        parser.exit(2, f"Refused: {exc}\n")
    print("Evidence manifest is consistent; it does not verify live configuration.")


if __name__ == "__main__":
    main()

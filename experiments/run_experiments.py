#!/usr/bin/env python3
"""Run DHCP and DNS measurements for three conditions, three times each."""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, TextIO


ROOT = Path(__file__).resolve().parents[1]
CLIENTS = (
    ("cn-client20", "192.168.20.0/24"),
    ("cn-client30", "192.168.30.0/24"),
)
CONDITIONS = ("reliable", "loss", "mixed")
CSV_FIELDS = (
    "condition",
    "run",
    "client_namespace",
    "subnet",
    "test",
    "status",
    "duration_ms",
    "address",
    "query",
    "detail",
)


def require_root() -> None:
    if os.name != "posix" or os.geteuid() != 0:
        raise RuntimeError("Run inside Ubuntu as root, for example: sudo python3 experiments/run_experiments.py")


def start_service(
    namespace: str, script: Path, arguments: List[str], log_file: TextIO
) -> subprocess.Popen:
    return subprocess.Popen(
        ["ip", "netns", "exec", namespace, sys.executable, str(script), *arguments],
        stdout=log_file,
        stderr=subprocess.STDOUT,
        cwd=str(ROOT),
    )


def apply_condition(condition: str) -> None:
    subprocess.run(
        ["bash", str(ROOT / "experiments" / "apply_netem.sh"), condition],
        check=True,
        cwd=str(ROOT),
    )


def make_row(
    condition: str,
    run_number: int,
    namespace: str,
    subnet: str,
    result: Dict[str, object],
) -> Dict[str, object]:
    return {
        "condition": condition,
        "run": run_number,
        "client_namespace": namespace,
        "subnet": subnet,
        "test": result.get("test", ""),
        "status": result.get("status", "failure"),
        "duration_ms": result.get("duration_ms", ""),
        "address": result.get("address", ""),
        "query": result.get("query", ""),
        "detail": result.get("detail", ""),
    }


def run_client(namespace: str) -> Dict[str, object]:
    try:
        completed = subprocess.run(
            ["ip", "netns", "exec", namespace, sys.executable, str(ROOT / "src" / "lab_client.py")],
            check=False,
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=45,
        )
    except subprocess.TimeoutExpired:
        failure_detail = "Client exceeded the 45-second per-run timeout"
        return {
            "dhcp": {
                "test": "dhcp_dora",
                "status": "failure",
                "duration_ms": "",
                "address": "",
                "query": "",
                "detail": failure_detail,
            },
            "dns": [
                {
                    "test": test_name,
                    "status": "skipped",
                    "duration_ms": "",
                    "address": "",
                    "query": name,
                    "detail": "Skipped because " + failure_detail,
                }
                for name, test_name in (
                    ("server.lab.test", "dns_local"),
                    ("example.com", "dns_upstream_first"),
                    ("example.com", "dns_upstream_repeat"),
                )
            ],
        }
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        return {
            "dhcp": {
                "test": "dhcp_dora",
                "status": "failure",
                "duration_ms": "",
                "address": "",
                "query": "",
                "detail": "Client process exited %d: %s" % (completed.returncode, detail),
            },
            "dns": [
                {
                    "test": test_name,
                    "status": "skipped",
                    "duration_ms": "",
                    "address": "",
                    "query": name,
                    "detail": "Skipped because client process failed",
                }
                for name, test_name in (
                    ("server.lab.test", "dns_local"),
                    ("example.com", "dns_upstream_first"),
                    ("example.com", "dns_upstream_repeat"),
                )
            ],
        }
    try:
        return json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        raise RuntimeError(
            "Client in %s returned invalid output: %s" % (namespace, completed.stdout)
        ) from error


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "experiments" / "results" / "results.csv",
        help="CSV destination (default: experiments/results/results.csv)",
    )
    parser.add_argument("--lease-seconds", type=int, default=120)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.lease_seconds <= 0 or args.runs < 1:
        parser.error("lease duration and number of runs must be positive")
    require_root()

    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    logs = output.parent / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    server_script = ROOT / "src" / "dhcp_server.py"
    relay_script = ROOT / "src" / "dhcp_relay.py"
    services: List[subprocess.Popen] = []
    log_handles: List[TextIO] = []
    rows: List[Dict[str, object]] = []

    try:
        server_log = (logs / "dhcp-server.log").open("a", encoding="utf-8")
        dns_log = (logs / "dns-resolver.log").open("a", encoding="utf-8")
        relay1_log = (logs / "relay-router1.log").open("a", encoding="utf-8")
        relay2_log = (logs / "relay-router2.log").open("a", encoding="utf-8")
        log_handles.extend((server_log, dns_log, relay1_log, relay2_log))
        services.append(
            start_service("cn-server", server_script, ["--lease-seconds", str(args.lease_seconds)], server_log)
        )
        services.append(
            start_service(
                "cn-router1",
                relay_script,
                ["--client-if", "eth1", "--server-if", "eth0", "--client-ip", "192.168.20.1"],
                relay1_log,
            )
        )
        services.append(
            start_service(
                "cn-router2",
                relay_script,
                ["--client-if", "eth1", "--server-if", "eth0", "--client-ip", "192.168.30.1"],
                relay2_log,
            )
        )
        time.sleep(0.5)
        exited = [process for process in services if process.poll() is not None]
        if exited:
            raise RuntimeError("A DHCP/DNS service exited during startup; inspect logs in %s" % logs)

        for condition in CONDITIONS:
            apply_condition(condition)
            for run_number in range(1, args.runs + 1):
                for namespace, subnet in CLIENTS:
                    resolver = start_service(
                        "cn-server", ROOT / "src" / "dns_resolver.py", [], dns_log
                    )
                    time.sleep(0.15)
                    if resolver.poll() is not None:
                        raise RuntimeError("DNS resolver failed to start; inspect logs in %s" % logs)
                    try:
                        result = run_client(namespace)
                    finally:
                        resolver.terminate()
                        try:
                            resolver.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            resolver.kill()
                            resolver.wait()
                    rows.append(make_row(condition, run_number, namespace, subnet, result["dhcp"]))
                    for dns_result in result["dns"]:
                        rows.append(make_row(condition, run_number, namespace, subnet, dns_result))

        with output.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print("Wrote %d measurement rows to %s" % (len(rows), output))
        for condition in CONDITIONS:
            selected = [row for row in rows if row["condition"] == condition]
            successes = sum(row["status"] == "success" for row in selected)
            print("%s: %d/%d successful measurements" % (condition, successes, len(selected)))
    finally:
        try:
            apply_condition("reliable")
        except (OSError, subprocess.CalledProcessError) as error:
            print("Could not clear network impairment: %s" % error, file=sys.stderr)
        for process in reversed(services):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        for handle in log_handles:
            handle.close()


if __name__ == "__main__":
    main()

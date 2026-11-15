# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///
"""Check the resolved Compose network boundary, including the Telegram profile."""

import json
import subprocess
import sys


def main() -> None:
    files = sys.argv[1:]
    if not files:
        raise SystemExit("Pass one or more Compose files")

    command = [
        "docker",
        "compose",
        "--env-file",
        ".env.example",
        "--profile",
        "telegram",
        *(part for file in files for part in ("-f", file)),
        "config",
        "--format",
        "json",
    ]
    config = json.loads(subprocess.run(command, check=True, capture_output=True, text=True).stdout)
    services = config["services"]
    production = "traefik" in services

    expected = {
        "backend": {"app_network", "data_network"},
        "bot": {"app_network"},
        "db": {"data_network"},
        "migrate": {"data_network"},
        "miniapp": {"app_network"},
        "scheduler": {"data_network"},
    }
    if production:
        expected["backend"].add("web_network")
        expected["miniapp"].add("web_network")
        expected["traefik"] = {"web_network"}

    errors = []
    for name, networks in expected.items():
        actual = set(services.get(name, {}).get("networks", {}))
        if actual != networks:
            errors.append(f"{name}: expected {sorted(networks)}, got {sorted(actual)}")

    data_members = {
        name for name, service in services.items() if "data_network" in service.get("networks", {})
    }
    if data_members != {"backend", "scheduler", "migrate", "db"}:
        errors.append(f"data_network members: {sorted(data_members)}")
    if config["networks"].get("data_network", {}).get("internal") is not True:
        errors.append("data_network must be internal")

    if errors:
        raise SystemExit("Compose network policy violated:\n" + "\n".join(errors))
    print(f"Compose network policy OK: {', '.join(files)}")


if __name__ == "__main__":
    main()

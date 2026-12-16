"""Create and verify a synthetic motor feeder and field input in a new workspace."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace

PROJECT = "demo-panel"
SOURCE = "demo"


def requests(include_motor=True):
    commands = []

    def put(table, **record):
        record.setdefault("source", SOURCE)
        if table == "sources":
            record.pop("source")
        commands.append({"op": "upsert", "table": table, "record": record})

    put(
        "sources",
        id=SOURCE,
        kind="synthetic",
        title="Synthetic training fixture",
        reference="Local example v1",
    )
    put("functions", id="incoming", family="power", title="Incoming supply")
    put(
        "functions",
        id="field-in",
        family="plc_input",
        title="Field input through terminal",
    )
    put("devices", id="supply", tag="SOURCE", kind="supply", enclosure="main")
    put("devices", id="dist", tag="BUS", kind="boundary", enclosure="main")
    for phase, role in [("l1", "line"), ("l2", "line"), ("l3", "line"), ("pe", "pe")]:
        put("potentials", id=phase, label=phase.upper(), role=role)
        put("nets", id=phase, potential=phase)
        put(
            "ports",
            id=f"src-{phase}",
            label=phase.upper(),
            device="supply",
            role=role,
            pe_origin=role == "pe",
        )
        put("ports", id=f"dist-{phase}", label=phase.upper(), device="dist", role=role)
        put(
            "wires",
            id=f"in-{phase}",
            net=phase,
            a=f"src-{phase}",
            b=f"dist-{phase}",
            function="incoming",
        )
    for item, tag, kind, zone in [
        ("button", "S1", "switch", "field"),
        ("terminal", "T1", "terminal", "main"),
        ("plc", "PLC1", "plc", "main"),
        ("ps", "PS1", "supply", "main"),
        ("branch", "B1", "boundary", "main"),
    ]:
        put("devices", id=item, tag=tag, kind=kind, enclosure=zone)
    put("potentials", id="signal", label="Signal", role="signal")
    put("potentials", id="p24", label="+24 VDC", role="positive")
    put("nets", id="signal", potential="signal")
    put("nets", id="p24", potential="p24")
    for name, owner, label, role in [
        ("s-out", "button", "OUT", "signal"),
        ("s-in", "button", "IN", "positive"),
        ("t-in", "terminal", "IN", "signal"),
        ("t-out", "terminal", "OUT", "signal"),
        ("di", "plc", "DI 0", "signal"),
        ("dc", "ps", "+", "positive"),
        ("aux", "branch", "Feed", "positive"),
    ]:
        put("ports", id=name, device=owner, label=label, role=role)
    put("strips", id="strip", tag="X1", enclosure="main")
    put(
        "terminals",
        id="term-1",
        strip="strip",
        position="1",
        inner="t-in",
        outer="t-out",
    )
    put(
        "channels",
        id="di-0",
        port="di",
        direction="DI",
        name="Start input",
        terminal="term-1",
    )
    put("cables", id="signal-cable", tag="W1")
    put("cores", id="signal-core", cable="signal-cable", label="1")
    put(
        "wires",
        id="s-field",
        net="signal",
        a="s-out",
        b="t-out",
        function="field-in",
        number="201",
        cable="signal-cable",
        core="signal-core",
    )
    put(
        "wires",
        id="s-panel",
        net="signal",
        a="t-in",
        b="di",
        function="field-in",
        number="202",
    )
    put(
        "wires",
        id="p-field",
        net="p24",
        a="dc",
        b="s-in",
        function="field-in",
        number="101",
    )
    put(
        "wires",
        id="p-branch",
        net="p24",
        a="dc",
        b="aux",
        function="field-in",
        number="103",
    )
    if include_motor:
        commands.append(
            {
                "op": "motor_feeder",
                "request": {
                    "id": "drive-1",
                    "title": "Motor 1 feeder",
                    "enclosure": "main",
                    "source": SOURCE,
                    "line_ports": ["src-l1", "src-l2", "src-l3"],
                    "pe_port": "src-pe",
                    "breaker_tag": "Q1",
                    "controller_tag": "K1",
                    "motor_tag": "M1",
                },
            }
        )
    return commands


def run(service: Panodraw):
    def call(name, **payload):
        return invoke(service, name, json.dumps(payload).encode())

    s = call(
        "project",
        operation="create",
        project_id=PROJECT,
        title="Demo panel",
        document="EX-01",
        issue_date="2026-01-01",
    )
    s = call(
        "design",
        project_id=PROJECT,
        expected_sha256=s["model_sha256"],
        commands=requests(),
    )
    s = call("numbering", project_id=PROJECT, expected_sha256=s["model_sha256"])
    call(
        "drawing",
        project_id=PROJECT,
        operation="build",
        build_id="review",
        expected_sha256=s["model_sha256"],
    )
    return call("verify", project_id=PROJECT, build_id="review")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    print(json.dumps(run(Panodraw(Workspace(parser.parse_args().workspace))), indent=2))

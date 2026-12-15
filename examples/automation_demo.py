"""Generate a synthetic two-enclosure drive, field I/O and networking review package."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from demo import SOURCE, requests

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes

PROJECT = "automation-review"


def commands():
    edits = requests(include_motor=False)

    def put(table, **data):
        edits.append(dict(op="upsert", table=table, record=dict(source=SOURCE, **data)))

    for key, tag in (
        ("vfd-motor", "W1M"),
        ("servo-motor", "W2M"),
        ("encoder", "W2E"),
        ("control-lan", "W10"),
        ("ecat-first", "W11"),
        ("ecat-next", "W12"),
        ("rs485-first", "W21"),
        ("rs485-next", "W22"),
    ):
        put("cables", id=key, tag=tag)
    for cable in ("vfd-motor", "servo-motor"):
        for phase in ("U", "V", "W", "PE"):
            put("cores", id=f"{cable}-{phase}", cable=cable, label=phase)
    for cable in ("rs485-first", "rs485-next"):
        for label in ("D1", "D0", "COM"):
            put("cores", id=f"{cable}-{label}", cable=cable, label=label)
    for unit, kind, tag, breaker, motor in (
        ("vfd", "vfd", "DRV1", "Q1", "M1"),
        ("servo", "servo", "DRV2", "Q2", "M2"),
    ):
        comm = [dict(id="ec-in", label="EC IN", interface="ethercat_in")]
        if kind == "vfd":
            comm.append(dict(id="ec-out", label="EC OUT", interface="ethercat_out"))
        edits.append(
            dict(
                op="drive_branch",
                request=dict(
                    id=unit,
                    title=f"{tag} {kind.upper()}",
                    enclosure="main",
                    motor_enclosure="field",
                    source=SOURCE,
                    kind=kind,
                    line_ports=["src-l1", "src-l2", "src-l3"],
                    pe_port="src-pe",
                    protection_tag=breaker,
                    drive_tag=tag,
                    motor_tag=motor,
                    communication_ports=comm,
                    motor_cable=f"{unit}-motor",
                    motor_cores=[
                        f"{unit}-motor-{label}" for label in ("U", "V", "W", "PE")
                    ],
                    feedback_cable="encoder" if kind == "servo" else None,
                ),
            )
        )
    put("devices", id="switch", tag="SW1", kind="network", enclosure="main")
    put("devices", id="remote-io", tag="RIO1", kind="network", enclosure="remote")
    put("devices", id="meter", tag="PM1", kind="network", enclosure="remote")
    for p, owner, label, interface in (
        ("lan-plc", "plc", "LAN", "ethernet"),
        ("lan-switch", "switch", "P1", "ethernet"),
        ("plc-ecat", "plc", "EC OUT", "ethercat_out"),
    ):
        put("ports", id=p, device=owner, label=label, role="data", interface=interface)
    for link, title, protocol, a, b in (
        ("control-lan", "Panel Ethernet", "ethernet", "lan-plc", "lan-switch"),
        ("ecat-first", "Controller to DRV1", "ethercat", "plc-ecat", "vfd-d-ec-in"),
        ("ecat-next", "DRV1 to DRV2", "ethercat", "vfd-d-ec-out", "servo-d-ec-in"),
    ):
        edits.append(
            dict(
                op="cable_link",
                request=dict(
                    id=link,
                    title=title,
                    source=SOURCE,
                    protocol=protocol,
                    a=a,
                    b=b,
                    cable=link,
                ),
            )
        )
    nodes = []
    for device in ("plc", "remote-io", "meter"):
        node = {}
        for short, label, interface in (
            ("d1", "D1", "rs485_d1"),
            ("d0", "D0", "rs485_d0"),
            ("common", "COM", "rs485_common"),
        ):
            key = f"{device}-rs-{short}"
            put(
                "ports",
                id=key,
                device=device,
                label=label,
                role="data",
                interface=interface,
            )
            node[short] = key
        nodes.append(node)
    edits.append(
        dict(
            op="rs485_bus",
            request=dict(
                id="serial-main",
                title="RS-485 PLC to remote instruments",
                source=SOURCE,
                nodes=nodes,
                segments=[
                    dict(cable=c, cores=[f"{c}-{core}" for core in ("D1", "D0", "COM")])
                    for c in ("rs485-first", "rs485-next")
                ],
            ),
        )
    )
    return edits


def run(service: Panodraw):
    def call(name, **payload):
        return invoke(service, name, json_bytes(payload))

    status = call(
        "project",
        operation="create",
        project_id=PROJECT,
        title="Automation review panel",
        document="QA-DRV-NET-01",
        issue_date="2026-12-16",
    )
    status = call(
        "design",
        project_id=PROJECT,
        expected_sha256=status["model_sha256"],
        commands=commands(),
    )
    status = call(
        "numbering", project_id=PROJECT, expected_sha256=status["model_sha256"]
    )
    build = call(
        "drawing",
        project_id=PROJECT,
        operation="build",
        build_id="review",
        expected_sha256=status["model_sha256"],
    )
    verification = call("verify", project_id=PROJECT, build_id="review")
    standards = call("validate", project_id=PROJECT, scope="iec", build_id="review")
    return dict(path=build["path"], verification=verification, iec=standards)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    result = run(Panodraw(Workspace(parser.parse_args().workspace)))
    print(json.dumps(result, indent=2, ensure_ascii=False))

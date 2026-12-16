"""Single-profile planning, PLC sheet packing and plotted connection checks."""

import pytest
from pydantic import ValidationError

from panodraw_mcp.diagrams import Composition
from panodraw_mcp.model import FieldCircuit, FieldDiagram
from panodraw_mcp.output import check_contacts
from panodraw_mcp.review import ViewEvidence
from panodraw_mcp.scene import Page, Stroke, make_scene


def test_removed_profile_cannot_be_rendered_or_submitted(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    with pytest.raises(ValueError, match="TECHNICAL_PROFILE_REQUIRED"):
        make_scene(p, "SIMPLE")
    with pytest.raises(ValidationError, match="TECHNICAL"):
        ViewEvidence(profile="SIMPLE", page=1, pdf_sha256="0" * 64, dxf_sha256="0" * 64)


def test_field_banks_paginate_without_repeating_or_dropping_channels(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    ch = next(c for c in p.channels if c.direction == "DI")
    channels = [ch.model_copy(update={"id": f"input{i}"}) for i in range(9)]
    branches = [
        FieldCircuit(channel=c.id, signal_terminal="t", device_kind="open")
        for c in channels
    ]
    first = FieldDiagram(
        id="a",
        title="Inputs",
        kind="field_inputs",
        source="source",
        circuits=branches[:2],
    )
    second = first.model_copy(update={"id": "b", "circuits": branches[2:]})
    layout = p.model_copy(update={"channels": channels, "diagrams": [first, second]})
    for size, counts in [((420, 297), [4, 4, 1]), ((297, 210), [2, 2, 2, 2, 1])]:
        groups = list(Composition(layout, size, {}).sheet_groups())
        assert list(map(len, groups)) == counts
        assert [branch.channel for group in groups for _, branch in group] == [
            c.id for c in channels
        ]


def test_only_shared_physical_ends_or_plain_crossings_can_touch():
    page = Page(1, "ctrl", "test", 420, 297)
    first = Stroke((0, 0), (20, 0), "wire", "a", "src", "relay")
    page.strokes = [
        first,
        Stroke((20, 0), (20, 15), "wire", "b", "relay", "dst"),
        Stroke((10, -5), (10, 5), "wire", "c", "x", "y"),
    ]
    check_contacts(page)
    for second in [
        Stroke((10, 0), (10, 5), "wire", "b", "relay", "dst"),
        Stroke((20, 0), (20, 5), "wire", "b", "wrong", "dst"),
        Stroke((20, 0), (10, 0), "wire", "b", "relay", "dst"),
    ]:
        page.strokes = [first, second]
        with pytest.raises(ValueError, match="AMBIGUOUS_CONDUCTOR_CONTACT"):
            check_contacts(page)
    page.strokes = [
        first,
        Stroke((20, 0), (20, 5), "wire", "a", "src", "relay"),
        Stroke((20, 0), (30, 0), "wire", "b", "relay", "dst"),
    ]
    with pytest.raises(ValueError, match="AMBIGUOUS_CONDUCTOR_CONTACT"):
        check_contacts(page)


def test_dc_crosslinks_and_feed_labels_stay_on_their_own_rows(active):
    from panodraw_mcp.model import (
        DCConsumers,
        DCPort,
        Device,
        DistributionDiagram,
        Net,
        Port,
        Potential,
        Strip,
        Terminal,
        Wire,
    )
    from panodraw_mcp.output import inspect_layout

    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    src = p.sources[0].id
    f = p.functions[0].id
    strip = Strip(id="rail", tag="X", enclosure="P", source=src)
    nodes = [
        Device(id=f"d{i}", tag=f"D{i}", source=src, kind="terminal", enclosure="P")
        for i in range(4)
    ]
    nodes.append(
        Device(id="controller", tag="PLC", source=src, kind="plc", enclosure="P")
    )
    terminals = [
        Terminal(
            id=f"t{i}",
            strip="rail",
            position=f"{i:02}",
            inner=f"a{i}",
            outer=f"b{i}",
            source=src,
        )
        for i in range(4)
    ]
    ports = [
        Port(id=f"{side}{i}", label=side, device=f"d{i}", role="positive", source=src)
        for i in range(4)
        for side in ("a", "b")
    ]
    ports.extend(
        Port(
            id=f"pin{i}",
            label=f"P{i}",
            device="controller",
            role="positive",
            source=src,
        )
        for i in range(4)
    )
    supply = Potential(id="plus", label="P", role="positive", source=src)
    net = Net(id="n", potential=supply.id, source=src)
    pairs = [("a0", "a1"), ("a2", "a3"), ("a0", "a2")] + [
        (f"b{i}", f"pin{i}") for i in range(4)
    ]
    wires = [
        Wire(
            id=f"w{i}", a=a, b=b, number=str(i + 10), net=net.id, function=f, source=src
        )
        for i, (a, b) in enumerate(pairs)
    ]
    bridge = DistributionDiagram(
        id="rail-plan",
        title="Rail",
        source=src,
        kind="terminal_distribution",
        chains=[["t0", "t1"], ["t2", "t3"]],
        crosslinks=[["t0", "t2"]],
    )
    consumers = DCConsumers(
        id="powers",
        title="Supply",
        source=src,
        kind="dc_consumers",
        groups=[[DCPort(feed=f"b{i}", port=f"pin{i}") for i in range(4)]],
    )
    scene = make_scene(
        p.model_copy(
            update=dict(
                diagrams=[bridge, consumers],
                devices=nodes,
                ports=ports,
                device_paths=[],
                terminals=terminals,
                strips=[strip],
                channels=[],
                wires=wires,
                nets=[net],
                potentials=[supply],
            )
        )
    )
    inspect_layout(scene)
    rail, controller = scene
    jumper = next(e for e in rail.strokes if e.identity == "w2" and e.a[0] == e.b[0])
    label = next(lab for lab in rail.labels if lab.text.startswith("12 "))
    assert 0 < label.x - jumper.a[0] < 3
    refs = sorted(
        (lab for lab in controller.labels if lab.target_page), key=lambda item: -item.y
    )
    assert len(refs) == 4
    for i, ref in enumerate(refs):
        assert f":{i:02} OUT" in ref.text
        assert abs(ref.y - ref.reference_xy[1]) <= 1.1

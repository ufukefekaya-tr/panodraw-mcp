import pytest


def test_raw_motor_topology_and_voltages(active):
    service, call, state = active
    p, sha = service.workspace.read(state["id"])

    def edit(*commands):
        return call(
            "design", project_id=p.id, expected_sha256=sha, commands=list(commands)
        )

    def change(table, key, **data):
        row = next(r for r in getattr(p, table) if r.id == key)
        return dict(op="upsert", table=table, record=row.model_dump() | data)

    lines = [
        dict(op="remove", table="wires", id=f"drive-1-motor-{i}") for i in range(1, 4)
    ]
    with pytest.raises(ValueError, match="MOTOR_FEED_INCOMPLETE"):
        edit(*lines)
    with pytest.raises(ValueError, match="MOTOR_VOLTAGE_MISMATCH"):
        edit(
            *(
                change(
                    "potentials", f"l{i}", voltage_v=v, current_type="ac", phase=f"L{i}"
                )
                for i, v in enumerate([220, 230, 220], 1)
            )
        )
    assert service.workspace.read(p.id)[1] == sha
    edit(*lines, change("devices", "drive-1-motor", service_state="unused"))
    assert service.validate(p.id, "connectivity")["status"] == "PASS"


def test_dc_positive_and_return_require_distinct_wired_roles(active):
    service, call, state = active

    def add(table, **data):
        return dict(op="upsert", table=table, record=dict(source="demo", **data))

    commands = [
        add("devices", id="dc-motor", kind="motor", tag="M2", enclosure="main"),
        add(
            "ports",
            id="dc-pos",
            device="dc-motor",
            label="+",
            role="positive",
            current_type="dc",
        ),
        add(
            "ports",
            id="dc-neg",
            device="dc-motor",
            label="-",
            role="return",
            current_type="dc",
        ),
        add("ports", id="supply-neg", device="ps", label="-", role="return"),
        add(
            "potentials",
            id="dc-zero",
            label="Return",
            role="return",
            current_type="dc",
            voltage_v=0,
        ),
        add("nets", id="dc-zero", potential="dc-zero"),
        add("wires", id="pos", a="dc", b="dc-pos", function="incoming", net="p24"),
        add(
            "wires",
            id="neg",
            a="supply-neg",
            b="dc-neg",
            function="incoming",
            net="dc-zero",
        ),
    ]

    def edit(items):
        return call(
            "design",
            project_id=state["id"],
            expected_sha256=state["model_sha256"],
            commands=items,
        )

    with pytest.raises(ValueError, match="MOTOR_FEED_INCOMPLETE dc-motor"):
        edit(commands[:-1])
    with pytest.raises(ValueError, match="MOTOR_MIXED_FEED dc-motor"):
        edit(
            commands
            + [add("ports", id="dc-ac", label="AC", device="dc-motor", role="line")]
        )
    edit(commands)
    assert service.validate(state["id"], "connectivity")["status"] == "PASS"
    assert "MOTOR_TOPOLOGY_UNASSESSED" not in {
        r["code"] for r in service.validate(state["id"])["rules"]
    }


def test_current_estimate_never_selects_protection(active):
    _, call, _ = active
    data = dict(
        output_kw=1e7, voltage_v=0.001, power_factor=0.9, efficiency=0.95, phases=3
    )
    report = call("calculate", inputs=data)
    assert report["status"] == report["scope_assessment"]["status"] == "NOT_RUN"
    assert report["current_a"] > 0 and report["protection_selection"] == "NOT_RUN"
    limits = dict(
        reference="Test envelope",
        min_output_kw=1,
        max_output_kw=10,
        min_voltage_v=200,
        max_voltage_v=450,
        phases=3,
    )
    report = call("calculate", inputs=data | dict(equipment_range=limits))
    assert report["status"] == "FAIL"
    inside = call(
        "calculate",
        inputs=data | dict(output_kw=2, voltage_v=230, equipment_range=limits),
    )
    assert inside["scope_assessment"]["status"] == "PASS"
    assert inside["engineering_qualification"] == "NOT_RUN"
    with pytest.raises(ValueError, match="CURRENT_ESTIMATE_OUT_OF_RANGE"):
        call("calculate", inputs=data | dict(output_kw=1e308))

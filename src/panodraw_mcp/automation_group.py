"""Compile declared automation units. Keys depend on the unit, never on list order."""

from collections import defaultdict

from .automation_request import Automation
from .integrity import _placeholder
from .io_profiles import check_point, configuration
from .mechanisms import Mechanism, PhaseAssignment
from .model import RECORD_TYPES, index, required, unique


def _missing(value):
    return _placeholder(value) or value.casefold() in {
        "pending",
        "none",
        "null",
        "belirsiz",
        "bilinmiyor",
    }


class _Compiler:
    def __init__(self, project, request: Automation, prior):
        self.req = request
        self.sources = index(project, "sources")
        self.classes = [
            project.imported.source_classes,
            project.declarations.source_classes,
        ]
        self.tables = defaultdict(list)
        self.coupling = dict(mechanisms=[], assignments=[], holding=[])
        self.controllers = {c.id: c for r in [*prior, request] for c in r.controllers}
        self.nodes = {n.id for r in [*prior, request] for n in r.nodes}
        self.nodes.update(x.id for r in [*prior, request] for x in r.axes)
        self.nodes.update(c.id for c in self.controllers.values() if not c.profile)
        self.references = {
            c.plc: c.analog_common for r in prior for c in r.circuits if c.analog_common
        }
        if self.evidence(request.source).kind != "user_decision":
            raise ValueError("AUTOMATION_DECISION_REQUIRED")
        if request.intent_id:
            brief = required(
                {b.intent.id: b for b in project.briefs},
                request.intent_id,
                "automation request",
            )
            families = {"servo" if x.kind == "servo" else "drive" for x in request.axes}
            if request.controllers or request.circuits:
                families.add("plc_io")
            if any(c.kind == "valve" for c in request.circuits):
                families.add("valve")
            if request.nodes or request.links:
                families.add("network")
            if not families.issubset(brief.intent.families):
                raise ValueError("AUTOMATION_INTENT_MISMATCH")

    def evidence(self, src):
        ref = required(self.sources, src, "automation source")
        if any(_missing(v) for v in (ref.reference, ref.title)):
            raise ValueError(f"AUTOMATION_SOURCE_REQUIRED {src}")
        if ref.kind not in {"manufacturer", "user_decision"} or any(
            src in group and group[src] != "user_decision" for group in self.classes
        ):
            raise ValueError(f"AUTOMATION_SOURCE_REQUIRED {src}")
        return ref

    def add(self, table, key, **values):
        values.setdefault("source", self.req.source)
        self.tables[table].append(dict(id=key, **values))
        return key

    def gap(self, key, reason):
        self.add("requirements", key, description=reason, input_needed=reason)

    def device(self, key, tag, kind, panel, **values):
        return self.add("devices", key, tag=tag, kind=kind, enclosure=panel, **values)

    def port(self, key, dev, label, role, **values):
        if _missing(label) or "?" in label:
            raise ValueError(f"AUTOMATION_ENDPOINT_REQUIRED {key}")
        return self.add("ports", key, device=dev, label=label, role=role, **values)

    def net(self, key, label, role, **ratings):
        self.add("potentials", key, label=label, role=role, **ratings)
        return self.add("nets", key, potential=key)

    def wire(self, key, fn, net, a, b, **values):
        return self.add("wires", key, function=fn, net=net, a=a, b=b, **values)

    def pin(self, key, ctrl, name, role):
        pin = (
            dict(physical_pin=name, pin_source=ctrl.profile.terminals)
            if ctrl.profile
            else {}
        )
        return self.port(key, ctrl.id, name, role, **pin)

    def controller(self, ctrl):
        spec = configuration(ctrl, self.evidence)
        part = (
            dict(
                manufacturer=spec.manufacturer,
                model=spec.model,
                part_source=ctrl.profile.terminals,
            )
            if spec
            else {}
        )
        self.device(ctrl.id, ctrl.tag, "plc", ctrl.enclosure, **part)
        dc = self.device(ctrl.id + "-dc", ctrl.supply_tag, "boundary", ctrl.enclosure)
        power = self.add(
            "functions",
            ctrl.id + "-dc",
            family="dc_consumers",
            title=ctrl.tag + " / DC",
        )
        common = self.add(
            "functions",
            ctrl.id + "-io",
            family="dc_consumers",
            title=ctrl.tag + " / I-O COM",
        )
        for suffix, name, role, v, endpoint in (
            ("plus", "+DC", "positive", ctrl.control_v, ctrl.output_common),
            ("zero", "0V", "return", 0, ctrl.input_common),
        ):
            key = ctrl.id + "-" + suffix
            self.net(key, name, role, voltage_v=v, current_type="dc")
            self.port(key, dc, name, role)
            end = self.port(key + "-supply", ctrl.id, name, role)
            self.wire(key, power, key, key, end)
            point = self.pin(key + "-com", ctrl, endpoint, role)
            self.wire(point, common, key, key, point)
        self.gap(
            ctrl.id + "-review",
            "Confirm CPU supply pins, loads, common distribution and live I/O configuration",
        )

    def landing(self, item, dev, panel):
        self.add("strips", item.id, tag=item.strip_tag, enclosure=panel)
        self.add("cables", item.id, tag=item.cable_tag)

        def connect(fn, suffix, lead, start, net, role):
            # A and B describe cable installation, never the direction of a signal.
            key = item.id + "-" + suffix
            self.device(key, item.strip_tag + ":" + lead.position, "terminal", panel)
            inner = self.port(key + "-in", key, "IN", role)
            outer = self.port(key + "-out", key, "OUT", role)
            self.add(
                "terminals",
                key,
                strip=item.id,
                position=lead.position,
                inner=inner,
                outer=outer,
            )
            self.add("cores", key, cable=item.id, label=lead.core)
            end = self.port(key + "-field", dev, lead.field_label, role)
            self.wire(key + "-a", fn, net, start, inner)
            self.wire(key + "-b", fn, net, outer, end, cable=item.id, core=key)
            return end

        return connect

    def circuit(self, c):
        ctrl = required(self.controllers, c.plc, "controller")
        check_point(ctrl, c, self.evidence)
        fn = self.add(
            "functions",
            c.id,
            family="valve_control" if c.kind == "valve" else "plc_io",
            title=c.title,
        )
        dev = self.device(
            c.id, c.field_tag, "sensor" if c.kind == "sensor" else "load", c.field
        )
        connect = self.landing(c, dev, ctrl.enclosure)
        ch = self.pin(c.id + "-point", ctrl, c.channel_label, "signal")
        self.add(
            "channels",
            c.id,
            port=ch,
            direction=c.direction,
            name=c.title,
            terminal=c.id + "-sig",
            address=c.address,
            address_source=c.address_source,
        )
        if not c.address:
            self.gap(c.id + "-address", "Provide the PLC address and its source")
        sig = self.net(c.id + "-sig", c.channel_label, "signal")
        a = connect(fn, "sig", c.signal, ch, sig, "signal")
        if c.analog_common:
            ref = c.plc + "-analog"
            if c.plc not in self.references:
                self.references[c.plc] = c.analog_common
                self.pin(ref, ctrl, c.analog_common, "signal")
                self.net(ref, c.analog_common, "signal")
            if self.references[c.plc] != c.analog_common:
                raise ValueError("ANALOG_REFERENCE_MISMATCH")
            b = connect(fn, "ref", c.reference, ref, ref, "signal")
        else:
            zero = c.plc + "-zero"
            b = connect(fn, "ref", c.reference, zero, zero, "return")
        if c.positive:
            plus = c.plc + "-plus"
            connect(fn, "supply", c.positive, plus, plus, "positive")
        if c.kind == "valve":
            coil = self.add("device_paths", c.id + "-coil", kind="coil", a=a, b=b)
            self.coupling["mechanisms"].append(
                dict(
                    id=dev,
                    device=dev,
                    kind="solenoid_valve",
                    coil=coil,
                    source=self.req.source,
                )
            )
        self.gap(
            c.id + "-review",
            "Confirm signal type, field supply, field pins, rating and protection",
        )

    def link(self, item, protocol, tag, a, b, source):
        self.evidence(source)
        key = item.id + "-link"
        self.add("functions", key, title=item.title, family="network", source=source)
        self.add("cables", key, tag=tag, source=source)
        self.net(key, protocol, "data")
        self.wire(key, key, key, a, b, cable=key, medium="cable_link", source=source)
        self.add(
            "network_segments",
            key,
            protocol=protocol,
            function=key,
            cable=key,
            wires=[key],
            source=source,
        )
        self.gap(key + "-review", "Confirm interface compatibility and cable assembly")

    def network(self, item):
        ends = []
        for side, endpoint in (("a", item.a), ("b", item.b)):
            if endpoint.device not in self.nodes:
                raise ValueError("NETWORK_NODE_REQUIRED")
            self.evidence(endpoint.source)
            ends.append(
                self.port(
                    item.id + "-" + side,
                    endpoint.device,
                    endpoint.label,
                    "data",
                    interface=endpoint.interface,
                    source=endpoint.source,
                )
            )
        self.link(item, item.protocol, item.cable_tag, *ends, self.req.source)

    def axis(self, x):
        feed = self.add(
            "functions", x.id + "-feed", family="drive_power", title=x.title + " / AC"
        )
        output = self.add(
            "functions",
            x.id + "-power",
            family="drive_power",
            title=x.title + " / " + x.kind.upper(),
        )
        supply = self.device(x.id + "-ac", x.supply_tag, "supply", x.enclosure)
        protection = self.device(
            x.id + "-prot", x.protection_tag, "protection", x.enclosure
        )
        drive = self.device(
            x.id, x.drive_tag, "drive", x.enclosure, description=x.kind.upper()
        )
        motor = self.device(
            x.id + "-motor", x.motor_tag, "motor", x.field, phase_count=3
        )
        connect = self.landing(x, motor, x.enclosure)
        poles = []
        for i, (phase, lead) in enumerate(zip("UVW", x.three_phase, strict=True), 1):
            line = f"L{i}"
            key = x.id + "-" + line
            ratings = dict(phase=line, voltage_v=x.supply_v, current_type="ac")
            self.net(key, line, "line", **ratings)
            start = self.port(key, supply, line, "line")
            a = self.port(key + "-a", protection, line, "line")
            b = self.port(key + "-b", protection, f"T{i}", "line")
            poles.append(self.add("device_paths", key, kind="breaker", a=a, b=b))
            inlet = self.port(key + "-inlet", drive, lead.inlet, "line")
            self.wire(key + "-1", feed, key, start, a)
            after = self.net(key + "-out", line, "line", **ratings)
            self.wire(key + "-2", feed, after, b, inlet)
            outlet = self.port(key + "-outlet", drive, lead.outlet, "line")
            net = self.net(
                x.id + "-" + phase, phase, "line", phase=phase, current_type="ac"
            )
            port = connect(output, phase, lead, outlet, net, "line")
            self.coupling["assignments"].append(
                dict(device=motor, port=port, phase=phase, source=self.req.source)
            )
        self.coupling["mechanisms"].append(
            dict(
                id=protection,
                device=protection,
                kind=x.protection,
                main=poles,
                source=self.req.source,
            )
        )
        pe = self.net(x.id + "-pe", "PE", "pe")
        self.port(pe, supply, "PE", "pe", pe_origin=True)
        end = self.port(x.id + "-gnd", drive, x.drive_earth, "pe")
        self.wire(pe, feed, pe, pe, end)
        connect(output, "pe", x.earth, pe, pe, "pe")
        if x.feedback:
            fb = x.feedback
            a = self.port(
                x.id + "-enc-a",
                drive,
                fb.drive_label,
                "data",
                interface="feedback_drive",
                source=fb.source,
            )
            b = self.port(
                x.id + "-enc-b",
                motor,
                fb.motor_label,
                "data",
                interface="feedback_motor",
                source=fb.source,
            )
            self.link(x, "motor_feedback", fb.cable_tag, a, b, fb.source)
        self.gap(
            x.id + "-review",
            "Confirm motor, drive, functional pins, protection ratings and control interfaces",
        )

    def compile(self):
        for ctrl in self.req.controllers:
            self.controller(ctrl)
        for axis in self.req.axes:
            self.axis(axis)
        for circuit in self.req.circuits:
            self.circuit(circuit)
        for node in self.req.nodes:
            self.device(node.id, node.tag, "network", node.enclosure)
            self.gap(
                node.id + "-review",
                "Confirm network device supply and connector specification",
            )
        for link in self.req.links:
            self.network(link)
        return self.tables, self.coupling


def expand(project, request):
    return _Compiler(project, request, project.automation).compile()


def audit(project):
    """Rebuild expected edges independently of mutable tables, including cable polarity."""
    if not project.automation:
        return
    unique((r.id.casefold() for r in project.automation), "automation group")
    if not project.coupling:
        raise ValueError("AUTOMATION_COUPLING_REQUIRED")
    actual = {}
    owned = set()

    def compare(name, rows, objects):
        if name not in actual:
            actual[name] = {(r.id if hasattr(r, "id") else r.port): r for r in objects}
        for row in rows:
            key = row.get("id", row.get("port"))
            target = required(actual[name], key, "automation " + name)
            if (name, key) in owned:
                raise ValueError(f"AUTOMATION_REUSE {name} {key}")
            owned.add((name, key))
            # Numbers and user-facing tags may change independently of electrical identity.
            schema = {"mechanisms": Mechanism, "assignments": PhaseAssignment}.get(
                name, RECORD_TYPES.get(name)
            )
            expected = schema.model_validate(row)
            for claim in ("tag", "address", "position", "label"):
                data = getattr(target, claim, None)
                if data and (_missing(data) or "?" in data):
                    raise ValueError(f"AUTOMATION_VALUE_REQUIRED {name} {key} {claim}")
            for field, value in expected:
                if field not in {"tag", "number"} and getattr(target, field) != value:
                    raise ValueError(f"AUTOMATION_DRIFT {name} {key} {field}")

    prior = []
    for req in project.automation:
        tables, coupling = _Compiler(project, req, prior).compile()
        for name, rows in tables.items():
            compare(name, rows, getattr(project, name))
        for name, rows in coupling.items():
            compare(name, rows, getattr(project.coupling, name))
        prior.append(req)
    unique(
        (
            (p.device, p.label.casefold())
            for p in project.ports
            if ("devices", p.device) in owned and ("terminals", p.device) not in owned
        ),
        "automation endpoint",
    )
    for port in project.ports:
        if ("devices", port.device) in owned and ("ports", port.id) not in owned:
            raise ValueError(f"AUTOMATION_PORT_UNDECLARED {port.id}")
    for channel in project.channels:
        if ("ports", channel.port) in owned and ("channels", channel.id) not in owned:
            raise ValueError(f"AUTOMATION_CHANNEL_UNDECLARED {channel.id}")
    for core in project.cores:
        if ("cables", core.cable) in owned and ("cores", core.id) not in owned:
            raise ValueError(f"AUTOMATION_CORE_UNDECLARED {core.id}")
    for path in project.device_paths:
        if ("device_paths", path.id) not in owned and any(
            ("ports", k) in owned for k in (path.a, path.b)
        ):
            raise ValueError(f"AUTOMATION_PATH_UNDECLARED {path.id}")
    for w in project.wires:
        if ("wires", w.id) not in owned and (
            ("cables", w.cable) in owned
            or any(("ports", k) in owned for k in (w.a, w.b))
        ):
            raise ValueError(f"AUTOMATION_ROUTE_UNDECLARED {w.id}")

"""Expand a declared direct-on-line motor group into the v2 electrical graph."""

from collections import defaultdict
from typing import NamedTuple

from .starter_request import Branch, DirectStart


class _Path(NamedTuple):
    id: str
    a: str
    b: str


class _Feed(NamedTuple):
    port: str
    net: str
    potential: str


class _Group:
    def __init__(self, req: DirectStart):
        self.req = req
        self.prefix = f"dol-{req.id}-"
        self.tables = defaultdict(list)
        self.coupling = dict(mechanisms=[], assignments=[], holding=[])
        ac = self.device(self.prefix + "ac", req.power_supply_tag, "supply")
        dc = self.device(self.prefix + "dc", req.control_supply_tag, "boundary")
        # The requested AC voltage denotes the nominal line-to-line supply.
        self.lines = [
            self.feed(
                ac,
                phase,
                phase,
                "line",
                phase=phase,
                current_type="ac",
                voltage_v=req.power_v,
            )
            for phase in ("L1", "L2", "L3")
        ]
        self.earth = self.feed(ac, "PE", "PE", "pe")
        self.positive = self.feed(
            dc, "plus", "+DC", "positive", current_type="dc", voltage_v=req.control_v
        )
        self.common = self.feed(
            dc, "common", "0V", "return", current_type="dc", voltage_v=0
        )

    def add(self, table, key, **values):
        self.tables[table].append(dict(id=key, source=self.req.source, **values))
        return key

    def device(self, key, tag, kind, **values):
        enclosure = self.req.field if kind == "motor" else self.req.enclosure
        return self.add(
            "devices", key, tag=tag, kind=kind, enclosure=enclosure, **values
        )

    def port(self, key, device, label, role, **values):
        return self.add("ports", key, device=device, label=label, role=role, **values)

    def feed(self, device, name, label, role, **values):
        key = self.prefix + "bus_" + name
        port = self.port(key, device, label, role, pe_origin=role == "pe")
        potential = self.add("potentials", key, label=label, role=role, **values)
        net = self.add("nets", key, potential=potential)
        return _Feed(port, net, potential)

    def path(self, device, name, kind, labels, role="positive"):
        key = f"{device}-{name}"
        a = self.port(key + "-a", device, labels[0], role)
        b = self.port(
            key + "-b", device, labels[1], "return" if kind == "coil" else role
        )
        self.add("device_paths", key, a=a, b=b, kind=kind)
        return _Path(key, a, b)

    def mechanism(self, device, kind, main, **values):
        self.coupling["mechanisms"].append(
            dict(
                id=device,
                device=device,
                kind=kind,
                source=self.req.source,
                main=[p.id for p in main],
                **values,
            )
        )

    def branch(self, branch: Branch):
        prefix = f"{self.prefix}{branch.id}-"
        number = branch.number
        power = self.add(
            "functions", prefix + "power", family="motor_power", title=branch.title
        )
        control = self.add(
            "functions", prefix + "control", family="motor_control", title=branch.title
        )

        def wire(function, name, a, b, net, **values):
            self.add(
                "wires", prefix + name, function=function, a=a, b=b, net=net, **values
            )

        def segment(name, feed):
            return self.add("nets", prefix + name, potential=feed.potential)

        motor = self.device(
            prefix + "motor",
            f"M{number}",
            "motor",
            phase_count=3,
            description=branch.title,
        )
        tag = "FU" if branch.protection == "fuse" else "QF"
        protection = self.device(prefix + "protection", f"{tag}{number}", "protection")
        contactor = self.device(prefix + "contactor", f"KM{number}", "contactor")
        overload = self.device(prefix + "overload", f"FR{number}", "protection")
        strip = self.add(
            "strips", prefix + "strip", tag=f"X{number}", enclosure=self.req.enclosure
        )
        cable = self.add("cables", prefix + "cable", tag=f"W{number}")

        def outlet(position, label, role, upstream, net):
            key = prefix + "terminal-" + position
            terminal = self.device(key, f"X{number}:{position}", "terminal")
            inner = self.port(key + "-in", terminal, "IN", role)
            outer = self.port(key + "-out", terminal, "OUT", role)
            self.add(
                "terminals",
                key,
                strip=strip,
                position=position,
                inner=inner,
                outer=outer,
            )
            core = self.add(
                "cores", prefix + "core-" + position, cable=cable, label=position
            )
            end = self.port(prefix + "motor-" + label, motor, label, role)
            wire(power, "panel-" + position, upstream, inner, net)
            wire(power, "field-" + position, outer, end, net, cable=cable, core=core)
            return end

        poles, contacts, sensors = [], [], []
        for i, (feed, label) in enumerate(zip(self.lines, "UVW", strict=True), 1):
            phase = f"L{i}"
            ends = (phase, f"T{i}")
            pole = self.path(protection, phase, "breaker", ends, "line")
            contact = self.path(contactor, phase, "normally_open", ends, "line")
            sensor = self.path(overload, phase, "breaker", ends, "line")
            poles.append(pole)
            contacts.append(contact)
            sensors.append(sensor)
            wire(power, "feed-" + phase, feed.port, pole.a, feed.net)
            wire(
                power,
                "protected-" + phase,
                pole.b,
                contact.a,
                segment("protected-" + phase, feed),
            )
            wire(
                power,
                "switched-" + phase,
                contact.b,
                sensor.a,
                segment("switched-" + phase, feed),
            )
            end = outlet(
                str(i), label, "line", sensor.b, segment("load-" + phase, feed)
            )
            self.coupling["assignments"].append(
                dict(device=motor, port=end, phase=phase, source=self.req.source)
            )
        outlet("PE", "PE", "pe", self.earth.port, self.earth.net)
        self.mechanism(protection, branch.protection, poles)

        tag = "FC" if branch.control_protection == "fuse" else "QC"
        guard = self.device(prefix + "guard", f"{tag}{number}", "protection")
        start_button = self.device(prefix + "start", f"S{number}A", "switch")
        stop_button = self.device(prefix + "stop", f"S{number}B", "switch")
        guard_path = self.path(guard, "main", "breaker", ("IN", "OUT"))
        stop = self.path(stop_button, "nc", "normally_closed", ("C", "NC"))
        trip = self.path(overload, "trip", "normally_closed", ("C", "NC"))
        start = self.path(start_button, "no", "normally_open", ("C", "NO"))
        hold = self.path(contactor, "hold", "normally_open", ("C", "NO"))
        coil = self.path(contactor, "coil", "coil", ("+", "-"))
        self.mechanism(guard, branch.control_protection, [guard_path])
        self.mechanism(stop_button, "pushbutton", [stop])
        self.mechanism(start_button, "pushbutton", [start])
        self.mechanism(overload, "thermal", sensors, auxiliary=[trip.id])
        self.mechanism(contactor, "coil", contacts, coil=coil.id, auxiliary=[hold.id])

        # Only the start button is bypassed by the contactor's own NO contact.
        hot, common = self.positive, self.common
        enabled = segment("enabled", hot)
        run = segment("run", hot)
        wire(control, "dc", hot.port, guard_path.a, hot.net)
        wire(control, "stop", guard_path.b, stop.a, segment("guarded", hot))
        wire(control, "trip", stop.b, trip.a, segment("stop-out", hot))
        wire(control, "start", trip.b, start.a, enabled)
        wire(control, "hold-in", start.a, hold.a, enabled)
        wire(control, "hold-out", hold.b, start.b, run)
        wire(control, "coil", start.b, coil.a, run)
        wire(control, "return", coil.b, common.port, common.net)
        self.coupling["holding"].append(
            dict(
                source=self.req.source,
                supply=hot.port,
                common=common.port,
                start=start.id,
                stop=stop.id,
                trip=trip.id,
                hold=hold.id,
                coil=coil.id,
            )
        )


def expand(req: DirectStart) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """Build only new records. The caller validates the request and merges the result."""
    group = _Group(req)
    for branch in sorted(req.branches, key=lambda b: b.id):
        group.branch(branch)
    return dict(group.tables), group.coupling

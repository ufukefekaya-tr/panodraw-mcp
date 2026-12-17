"""Produce a deterministic v2 Panodraw command batch from a synthetic machine brief."""

import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = "brief"
CREATE = dict(
    operation="create",
    project_version="v2",
    project_id="tf-vac-01",
    title="Termoplastik vakum şekillendirme",
    document="TF-VAC-01",
    issue_date="2026-12-17",
    profile=dict(language="tr", paper="A3"),
)
rows = defaultdict(dict)
operators = {}
assignments = []
wire_potentials = {}
parents = {}


def add(table, key, **values):
    record = dict(id=key, **values)
    if table != "sources":
        record["source"] = SOURCE
    assert rows[table].setdefault(key, record) == record, (table, key, values)
    return key


def device(tag, kind, enclosure, description, mechanism=None, **options):
    add(
        "devices",
        tag,
        kind=kind,
        enclosure=enclosure,
        tag=tag,
        description=description,
        **options,
    )
    if mechanism:
        operators[tag] = dict(
            id=tag,
            device=tag,
            kind=mechanism,
            source=SOURCE,
            main=[],
            auxiliary=[],
            coil=None,
        )


def fn(n, family, title):
    assert len(title) < 40
    return add("functions", f"F{n:02d}", family=family, title=title)


def point(device, label, pot, **opts):
    assert device in rows["devices"] and len(label) <= 6
    suffix = {"İÇ": "in", "DIŞ": "out"}.get(
        label, label.replace("+", "p").replace("-", "m")
    )
    key = device + "-" + suffix
    parents.setdefault(key, key)
    return add(
        "ports",
        key,
        device=device,
        label=label,
        role=rows["potentials"][pot]["role"],
        **opts,
    )


def root(port):
    while port != parents[port]:
        port = parents[port]
    return port


def join(a, b):
    parents[root(b)] = root(a)


def terminal(strip, pos, pot, reverse=False):
    key = strip + "-" + str(pos)
    tag = f"{strip}:{pos}"
    assert len(tag) <= 6
    add(
        "devices",
        key,
        tag=tag,
        kind="terminal",
        enclosure=rows["strips"][strip]["enclosure"],
    )
    inner, outer = point(key, "İÇ", pot), point(key, "DIŞ", pot)
    add("terminals", key, strip=strip, position=str(pos), inner=inner, outer=outer)
    join(inner, outer)
    return (outer, inner, pot) if reverse else (inner, outer, pot)


def path(owner, pole, left, right, pot, out=None, group="main"):
    op = operators[owner]
    out = out or pot
    kind = (
        "coil"
        if group == "coil"
        else "breaker"
        if group == "main" and rows["devices"][owner]["kind"] == "protection"
        else "normally_open"
    )
    a, b = point(owner, left, pot), point(owner, right, out)
    key = add("device_paths", f"{owner}-{pole}", a=a, b=b, kind=kind)
    if group == "coil":
        assert op["coil"] is None
        op["coil"] = key
    else:
        op[group].append(key)
    return a, b, out


def cable(tag, conductor):
    add("cables", tag, tag=tag)
    core = add("cores", f"{tag}-{conductor}", cable=tag, label=str(conductor))
    return dict(cable=tag, core=core)


def wire(func, pot, a, b, **opts):
    for port in (a, b):
        assert rows["ports"][port]["role"] == rows["potentials"][pot]["role"]
    join(a, b)
    key = f"W{len(rows['wires']) + 1:04d}"
    wire_potentials[key] = pot
    return add("wires", key, function=func, a=a, b=b, **opts)


def lane(func, pot, start, *steps):
    """Every tuple is an internal path. Each cable dict annotates just the next wire."""
    options = {}
    for step in steps[:-1]:
        if isinstance(step, dict):
            assert not options
            options = step
            continue
        entry, exit_port, outgoing = step
        wire(func, pot, start, entry, **options)
        start, pot, options = exit_port, outgoing, {}
    wire(func, pot, start, steps[-1], **options)


def channel(owner, key, name, term=None):
    port = point(owner, key, "SIG")
    add(
        "channels",
        owner + "-" + key,
        port=port,
        direction=key[:2],
        name=name,
        terminal=term,
    )
    return port


def finish():
    nets = {}
    for key, row in rows["wires"].items():
        end = root(row["a"])
        name = nets.setdefault(end, f"N{len(nets) + 1:03d}")
        row["net"] = add("nets", name, potential=wire_potentials[key])
    commands = [
        dict(op="upsert", table=table, record=item)
        for table, items in rows.items()
        for item in items.values()
    ]
    commands.append(
        dict(
            op="coupling",
            value=dict(
                mechanisms=list(operators.values()), assignments=assignments, holding=[]
            ),
        )
    )
    return {"create": CREATE, "commands": commands}


add(
    "sources",
    SOURCE,
    kind="synthetic",
    title="TF-VAC-01 işlev denemesi",
    reference="brief.txt • İki pano ve saha ekipmanı için sentetik topoloji. Uç adları işlevseldir.",
    document_sha256=sha256((HERE / "brief.txt").read_bytes()).hexdigest(),
)
for i, (description, need) in enumerate(
    [
        (
            "Üç faz ve PE, ayrı 24 V DC dağıtımı",
            "Şebeke verisi, koruma koordinasyonu, kesitler, bağlantı kapasiteleri ve PE hesabı",
        ),
        (
            "KM1, VFD1, SD1 ve PC1 güç kolları",
            "Sürücü, motor, ısıtıcı ve kumanda devresi seçimleri ile üretici belgeleri",
        ),
        (
            "Toplam 6 DI, 4 DO, 2 AI, 2 AO",
            "Pinler, fiziksel adresler, sinyal uyumu ve analog aralıklar",
        ),
        (
            "Ethernet ağı ve servo geri beslemesi",
            "Ağ protokolü, konnektör, kablo ve ekranlama ayrıntıları",
        ),
        (
            "S1 harici çalışma iznini bildirir",
            "Risk değerlendirmesi, bağımsız aşırı sıcaklık ve hareket emniyeti, duruş ve yeniden başlama koşulları",
        ),
        (
            "HMI ve PLC üzerinden çevrim yönetimi",
            "PLC programı, reçete sınırları, hata senaryoları ve çevrim testleri",
        ),
    ],
    1,
):
    add("requirements", f"R{i}", description=description, input_needed=need)

lines = ["L1", "L2", "L3"]
for label in [*lines, "U", "V", "W"]:
    add("potentials", label, role="line", phase=label, label=label, current_type="ac")
for key, label, role in [
    ("PE", "PE", "pe"),
    ("SIG", "S", "signal"),
    ("ETH", "ETH", "data"),
    ("FB", "ENC", "data"),
]:
    add("potentials", key, role=role, label=label)
add("potentials", "P", role="positive", label="+24V", voltage_v=24, current_type="dc")
add("potentials", "M", role="return", label="0V", voltage_v=0, current_type="dc")
for panel, strips in [
    ("P1", "XG X1 X2 X3 X12 X13 X14"),
    ("P2", "X21 X22 X4 X5 X6 X7 X8 X9"),
]:
    for strip in strips.split():
        add("strips", strip, tag=strip, enclosure=panel)

device("NET", "supply", "TESIS", "Tesis şebekesi")
device("Q0", "switch", "P1", "Ana ayırıcı", "rotary")
device("Q2", "switch", "P2", "Saha panosu ayırıcısı", "rotary")
for i, desc in enumerate(
    ["Ana giriş", "Pompa", "Fan", "Kızak", "P2 hattı", "Isıtma", "DC kaynak"]
):
    device(
        f"QF{i}", "protection", "P2" if i == 5 else "P1", desc + " koruması", "breaker"
    )
for i in [1, 2]:
    panel = f"P{i}"
    device(f"B{i}", "boundary", panel, "Faz ve PE dağıtım noktaları")
    device(f"D{i}", "boundary", panel, "24 V DC dağıtım noktaları")
    device(f"FU{i}", "protection", "P1", panel + " DC koruması", "fuse")
device("KM1", "contactor", "P1", "Pompa kontaktörü", "coil")
device("FR1", "protection", "P1", "Pompa termiği", "thermal")
device("G1", "dc_supply", "P1", "Üç faz girişli DC kaynak")
device("PLC", "plc", "P1", "Makine kontrolü")
device("RIO1", "plc", "P2", "Uzak I/O")
device("SW1", "network", "P1", "Ethernet anahtarı")
device("HMI", "network", "P1", "Operatör paneli")
device("VFD1", "drive", "P1", "Fan sürücüsü")
device("SD1", "drive", "P1", "Kızak servo sürücüsü")
device("PC1", "custom", "P2", "Isıtma güç kontrolörü")
device("K1", "relay", "P2", "Valf ara rölesi", "coil")
device("YV1", "load", "SAHA", "Vakum valfi", "solenoid")
device("S1", "switch", "SAHA", "Harici çalışma izni durum kontağı", "switch")
device("EH1", "heater", "SAHA", "Levha ısıtıcı grubu")
for n, name in enumerate(["Vakum pompası", "Soğutma fanı", "Kızak servosu"], 1):
    device(f"M{n}", "motor", "SAHA", name, phase_count=3)
for tag, name in [
    ("B3", "Levha algılayıcısı"),
    ("B4", "Çerçeve algılayıcısı"),
    ("BT1", "Pirometre"),
    ("BP1", "Vakum vericisi"),
]:
    device(tag, "sensor", "SAHA", name)


def pole(device, i, pot):
    return path(device, i, f"L{i}", f"T{i}", pot)


def earth(dev):
    return point(dev, "PE", "PE")


def dc(dev, pot):
    return point(dev, "+24V" if pot == "P" else "0V", pot)


def load_end(dev, label, pot):
    port = point(dev, label, pot)
    assignments.append(dict(device=dev, port=port, phase=pot, source=SOURCE))
    return port


f = fn(1, "incoming", "P1 şebeke girişi ve ana ayırma")
for i, pot in enumerate(lines, 1):
    lane(
        f,
        pot,
        point("NET", pot, pot),
        cable("W01", i),
        terminal("XG", i, pot, True),
        pole("Q0", i, pot),
        pole("QF0", i, pot),
        point("B1", pot, pot),
    )
lane(
    f,
    "PE",
    point("NET", "PE", "PE", pe_origin=True),
    cable("W01", "PE"),
    terminal("XG", "PE", "PE", True),
    earth("B1"),
)

f = fn(2, "incoming", "P1 ile P2 arası güç dağıtımı")
for i, pot in enumerate(lines, 1):
    lane(
        f,
        pot,
        point("B1", pot, pot),
        pole("QF4", i, pot),
        terminal("X12", i, pot),
        cable("W02", i),
        terminal("X21", i, pot, True),
        pole("Q2", i, pot),
        point("B2", pot, pot),
    )
lane(
    f,
    "PE",
    earth("B1"),
    terminal("X12", "PE", "PE"),
    cable("W02", "PE"),
    terminal("X21", "PE", "PE", True),
    earth("B2"),
)

f = fn(3, "motor_power", "Vakum pompası doğrudan yol verme")
for i, (pot, pin) in enumerate(zip(lines, "UVW", strict=True), 1):
    lane(
        f,
        pot,
        point("B1", pot, pot),
        pole("QF1", i, pot),
        pole("KM1", i, pot),
        pole("FR1", i, pot),
        terminal("X1", i, pot),
        cable("W03", i),
        load_end("M1", pin, pot),
    )
lane(f, "PE", earth("B1"), terminal("X1", "PE", "PE"), cable("W03", "PE"), earth("M1"))

for n, drive, load, bus, protection, caption, family, branch in [
    (4, "VFD1", "M2", "B1", "QF2", "Soğutma fanı", "drive_power", 2),
    (6, "SD1", "M3", "B1", "QF3", "Kızak servosu", "drive_power", 3),
    (8, "PC1", "EH1", "B2", "QF5", "Levha ısıtma", "heater_power", 4),
    (10, "G1", None, "B1", "QF6", "24 V DC kaynak", "dc_supply", None),
]:
    f = fn(n, family, caption + " güç girişi")
    for i, pot in enumerate(lines, 1):
        lane(
            f,
            pot,
            point(bus, pot, pot),
            pole(protection, i, pot),
            point(drive, pot, pot),
        )
    lane(f, "PE", earth(bus), earth(drive))
    if load:
        f = fn(n + 1, family, caption + " güç çıkışı")
        strip, cord = f"X{branch}", f"W{branch + 2:02d}"
        for i, pot in enumerate(lines if load == "EH1" else "UVW", 1):
            output = f"T{i}" if load == "EH1" else pot
            lane(
                f,
                pot,
                point(drive, output, pot),
                terminal(strip, i, pot),
                cable(cord, i),
                load_end(load, pot, pot),
            )
        lane(
            f,
            "PE",
            earth(bus),
            terminal(strip, "PE", "PE"),
            cable(cord, "PE"),
            earth(load),
        )

f = fn(11, "dc_supply", "P1 kumanda dağıtımı")
lane(f, "P", dc("G1", "P"), path("FU1", 1, "G", "C", "P"), dc("D1", "P"))
lane(f, "M", dc("G1", "M"), dc("D1", "M"))
f = fn(12, "dc_supply", "P2 kumanda dağıtımı")
for i, pot in enumerate(["P", "M"], 1):
    elements = [path("FU2", 1, "G", "C", "P")] if i == 1 else []
    lane(
        f,
        pot,
        dc("G1", pot),
        *elements,
        terminal("X13", i, pot),
        cable("W07", i),
        terminal("X22", i, pot, True),
        dc("D2", pot),
    )

for n, (dev, bus, name) in enumerate(
    [
        ("PLC", "D1", "PLC"),
        ("HMI", "D1", "Operatör paneli"),
        ("SW1", "D1", "Ağ anahtarı"),
        ("RIO1", "D2", "Uzak I/O"),
        ("PC1", "D2", "Isıtma kontrolü"),
    ],
    13,
):
    f = fn(n, "dc_consumers", name + " beslemesi")
    for pot in ("P", "M"):
        lane(f, pot, dc(bus, pot), dc(dev, pot))

f = fn(18, "pump_control", "Vakum pompası komutu")
lane(
    f,
    "SIG",
    channel("PLC", "DO01", "Pompa çalıştır"),
    path("KM1", "coil", "A1", "A2", "SIG", "M", "coil"),
    dc("D1", "M"),
)
for n, owner, key, label in [
    (19, "KM1", "DI01", "Pompa kontaktörü çekili"),
    (20, "FR1", "DI02", "Pompa termiği açtı"),
]:
    f = fn(n, "pump_control", label)
    lane(
        f,
        "P",
        dc("D1", "P"),
        path(owner, "aux", "C", "NO", "P", "SIG", "auxiliary"),
        channel("PLC", key, label),
    )
f = fn(21, "fan_control", "Fan komutu ve arıza geri bildirimi")
lane(f, "SIG", channel("PLC", "DO02", "Fan çalıştır"), point("VFD1", "RUN", "SIG"))
lane(f, "SIG", point("VFD1", "FLT", "SIG"), channel("PLC", "DI03", "Fan arızası"))
lane(f, "M", dc("D1", "M"), point("VFD1", "DCM", "M"))

f = fn(22, "external_state", "Harici çalışma izni durumu")
lane(
    f,
    "P",
    dc("D1", "P"),
    terminal("X14", 1, "P"),
    cable("W08", 1),
    path("S1", "status", "C", "NO", "P", "SIG"),
    cable("W08", 2),
    terminal("X14", 2, "SIG", True),
    channel("PLC", "DI04", "Harici izin", "X14-2"),
)

f = fn(23, "valve_control", "Vakum valfi röle komutu")
lane(
    f,
    "SIG",
    channel("RIO1", "DO01", "Vakum seç"),
    path("K1", "coil", "A1", "A2", "SIG", "M", "coil"),
    dc("D2", "M"),
)
f = fn(24, "valve_control", "Vakum valfi bobini")
lane(
    f,
    "P",
    dc("D2", "P"),
    path("K1", "valve", "C", "NO", "P"),
    terminal("X5", 1, "P"),
    cable("W09", 1),
    path("YV1", "coil", "A1", "A2", "P", "M", "coil"),
    cable("W09", 2),
    terminal("X5", 2, "M", True),
    dc("D2", "M"),
)

f = fn(25, "heater_control", "Isıtma izni")
lane(f, "SIG", channel("RIO1", "DO02", "Isıtma izni"), point("PC1", "EN", "SIG"))
for n, plc, control, title, family in [
    (26, "PLC", "VFD1", "Fan hız referansı", "analog_output"),
    (27, "RIO1", "PC1", "Isıtma güç referansı", "analog_output"),
]:
    f = fn(n, family, title)
    lane(f, "SIG", channel(plc, "AO01", title), point(control, "REF+", "SIG"))
    lane(f, "SIG", point(plc, "AO01-", "SIG"), point(control, "REF-", "SIG"))

for n, sensor, channel_id, label in [
    (28, "B3", "DI01", "Levha mevcut"),
    (29, "B4", "DI02", "Çerçeve kapalı"),
    (30, "BT1", "AI01", "Levha yüzey sıcaklığı"),
    (31, "BP1", "AI02", "Kalıp vakumu"),
]:
    is_analog = channel_id.startswith("A")
    f = fn(n, "analog_input" if is_analog else "field_input", label)
    strip, cord = f"X{n - 22}", f"W{n - 18}"
    for i, pot in enumerate(("P", "M"), 1):
        lane(
            f,
            pot,
            dc("D2", pot),
            terminal(strip, i, pot),
            cable(cord, i),
            dc(sensor, pot),
        )
    lane(
        f,
        "SIG",
        point(sensor, "OUT+" if is_analog else "OUT", "SIG"),
        cable(cord, 3),
        terminal(strip, 3, "SIG", True),
        channel("RIO1", channel_id, label, strip + "-3"),
    )
    if is_analog:
        lane(
            f,
            "SIG",
            point(sensor, "OUT-", "SIG"),
            cable(cord, 4),
            terminal(strip, 4, "SIG", True),
            point("RIO1", channel_id + "-", "SIG"),
        )


def link(f, cord, protocol, pot, a, b):
    add("cables", cord, tag=cord)
    key = wire(f, pot, a, b, medium="cable_link", cable=cord)
    add(
        "network_segments",
        "L-" + cord,
        protocol=protocol,
        cable=cord,
        function=f,
        wires=[key],
    )


f = fn(32, "ethernet", "Ethernet makine ağı")
for i, dev in enumerate(("PLC", "HMI", "RIO1", "SD1"), 1):
    link(
        f,
        f"W{13 + i}",
        "ethernet",
        "ETH",
        point("SW1", f"E{i}", "ETH", interface="ethernet"),
        point(dev, "ETH", "ETH", interface="ethernet"),
    )
f = fn(33, "motor_feedback", "Kızak enkoderi geri beslemesi")
link(
    f,
    "W18",
    "motor_feedback",
    "FB",
    point("SD1", "ENC", "FB", interface="feedback_drive"),
    point("M3", "ENC", "FB", interface="feedback_motor"),
)


if __name__ == "__main__":
    target = HERE / "thermo.json"
    raw = (json.dumps(finish(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if target.exists():
        if target.read_bytes() != raw:
            raise SystemExit(
                "Existing thermo.json differs. Preserve the original before generating a new case."
            )
    else:
        with target.open("xb") as out:
            out.write(raw)
    print(target, sha256(raw).hexdigest())
    print({k: len(v) for k, v in rows.items()})

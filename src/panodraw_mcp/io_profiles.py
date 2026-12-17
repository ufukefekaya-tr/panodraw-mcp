"""Opt-in I/O configurations. No vendor artwork or inference from order codes."""

from dataclasses import dataclass

from .model import required


@dataclass(frozen=True)
class Configuration:
    manufacturer: str
    model: str
    pin_digest: str
    address_digest: str
    dc: float
    common: tuple[str, str, str]
    points: tuple[tuple[str, str, str], ...]


# AutomationDirect C0-USER-M, ch. 2 pp. 58-60: voltage pins and commons.
# Ch. 3 Rev Q pp. 38, 42, 44: CPU column and voltage monitor example.
# This exact selection uses C1 at 0 V and switches +24 V through relay common C2.
CONFIGURATIONS = {
    "click_02dr_voltage_example": Configuration(
        "AutomationDirect",
        "C0-02DR-D",
        "ea08d515b843ea55c96f128c15103000028c76e587b0ff8ad98b13ccfb15f0b5",
        "82e374d7253644771a0f40b2845b6d4935fd1f22fb81b1537669ee64e57e6313",
        24,
        ("C1", "C2", "ACOM"),
        (
            ("DI", "X1", "X001"),
            ("DI", "X2", "X002"),
            ("DI", "X3", "X003"),
            ("DI", "X4", "X004"),
            ("DO", "Y1", "Y001"),
            ("DO", "Y2", "Y002"),
            ("DO", "Y3", "Y003"),
            ("DO", "Y4", "Y004"),
            ("AI", "AD1V", "DF1"),
            ("AI", "AD2V", "DF2"),
            ("AO", "DA1V", "DF3"),
            ("AO", "DA2V", "DF4"),
        ),
    ),
}


def configuration(ctrl, evidence):
    if not ctrl.profile:
        return None
    profile = ctrl.profile
    spec = required(CONFIGURATIONS, profile.profile, "IO_CONFIGURATION")
    for src, expected in (
        (profile.terminals, spec.pin_digest),
        (profile.addresses, spec.address_digest),
    ):
        ref = evidence(src)
        if ref.kind != "manufacturer" or ref.document_sha256 != expected:
            raise ValueError(f"IO_DOCUMENT_MISMATCH {src}")
    if (
        ctrl.control_v != spec.dc
        or (ctrl.input_common, ctrl.output_common) != spec.common[:2]
    ):
        raise ValueError("IO_COMMON_OR_SUPPLY_MISMATCH")
    return spec


def check_point(ctrl, point, evidence):
    spec = configuration(ctrl, evidence)
    if spec:
        if point.analog_common and point.analog_common != spec.common[2]:
            raise ValueError("IO_COMMON_MISMATCH")
        valid = {(d, k): v for d, k, v in spec.points}
        addr = required(valid, (point.direction, point.channel_label), "IO_POINT")
        if point.address and (
            point.address != addr or point.address_source != ctrl.profile.addresses
        ):
            raise ValueError("IO_CONFIGURATION_MISMATCH")
    elif point.address and evidence(point.address_source).kind != "user_decision":
        raise ValueError("EXPLICIT_ADDRESS_DECISION_REQUIRED")

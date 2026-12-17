import hashlib
import json

import pytest
from pydantic import ValidationError

from panodraw_mcp import parts
from panodraw_mcp.cli import invoke
from panodraw_mcp.parts import Parts, library
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace


def test_finder_interface_is_the_assembly():
    item = next(p for p in library().parts if p.order_code == "38.51.7.024.0050")
    assert item.manufacturer == "Finder"
    assert item.document.revision == "I-2026"
    assert item.assembly == ("34.51.7.024.0010", "93.01.7.024")
    assert item.document.rights == "reference_only"
    assert (item.order.page, item.variant_key.page) == (18, 10)
    assert {(t.pin, t.role, t.evidence.page) for t in item.terminals} == {
        ("A1", "coil", 5),
        ("A2", "coil", 5),
        ("11", "common", 5),
        ("12", "NC", 5),
        ("14", "NO", 5),
    }


@pytest.mark.parametrize(
    "invalid",
    ["hash", "edition", "provenance", "pin", "duplicate", "locator", "page", "rights"],
)
def test_broken_source_contract(invalid):
    data = library().model_dump(mode="json")
    p = data["parts"][0]
    if invalid == "hash":
        p["document"]["sha256"] = "bogus"
    elif invalid == "edition":
        p["document"]["revision"] = ""
    elif invalid == "provenance":
        p["document"]["url"] = "file:///server/share/doc.pdf"
    elif invalid == "pin":
        p["terminals"].append(p["terminals"][0])
    elif invalid == "duplicate":
        data["parts"].append(p)
    elif invalid == "locator":
        p["terminals"][0]["evidence"]["locator"] = " "
    elif invalid == "page":
        p["order"]["page"] = p["document"]["pages"] + 1
    elif invalid == "rights":
        p["document"]["rights"] = "public_domain"
    with pytest.raises(ValidationError):
        Parts.model_validate_json(json.dumps(data))


def test_catalog_document_gate(tmp_path, monkeypatch):
    # Exercise the byte gate with invented data. Vendor files are not distributed.
    data = library().model_dump(mode="json")
    data["parts"] = data["parts"][:1]
    sample = data["parts"][0]
    sample.update(manufacturer="Test", order_code="A.1-01")
    raw = b"test document"
    sha = hashlib.sha256(raw).hexdigest()
    sample["document"].update(sha256=sha, revision="R1")
    fixture = Parts.model_validate_json(json.dumps(data))
    monkeypatch.setattr(parts, "library", lambda: fixture)
    service = Panodraw(Workspace(tmp_path))
    result = service.catalog(query="A.1")
    assert "terminals" not in result["parts"][0]
    assert "scope" not in result["parts"][0]
    request = dict(
        manufacturer="Test", order_code="A.1-01", revision="R1", document_sha256=sha
    )

    def lookup(**changes):
        args = json.dumps({"part": {**request, **changes}}).encode()
        return invoke(service, "catalog", args)

    assert lookup()["reason"] == "MISSING_FILE"
    doc = tmp_path / "evidence" / sha
    doc.parent.mkdir()
    doc.write_bytes(raw)
    assert lookup()["part"] == fixture.parts[0].model_dump(
        mode="json", exclude_none=True
    )
    assert not lookup()["project_changed"]
    for wrong in (
        dict(order_code="A.1-01 "),
        dict(order_code="A.1"),
        dict(manufacturer="Other"),
        dict(revision="R2"),
        dict(document_sha256="b" * 64),
    ):
        response = lookup(**wrong)
        assert response["status"] == "FAIL" and "part" not in response
    with pytest.raises(ValidationError):
        lookup(document_sha256="../docs")
    with pytest.raises(ValidationError):
        lookup(path="outside")
    with pytest.raises(ValueError, match="PART_LOOKUP_MUST_BE_SEPARATE"):
        service.catalog(query="similar", part=parts.PartRequest(**request))
    doc.write_bytes(raw + b".")
    changed = lookup()
    assert changed["reason"] == "DIGEST_MISMATCH" and "part" not in changed
    assert not (tmp_path / "projects").exists()


def test_product_groups_are_scoped():
    by_code = {item.order_code: item for item in library().parts}
    assert {p.family for p in by_code.values()} >= {
        "plc",
        "drive",
        "servo",
        "valve",
        "relay",
        "terminal",
    }
    assert len({p.manufacturer for p in by_code.values()}) >= 2
    assert len(by_code["ZL-RTB20-1"].terminals) == 48
    plc = by_code["C0-00DR-D"]
    assert not plc.complete
    io = {t.pin: (t.address, t.common_pin) for t in plc.terminals if t.address}
    assert len(io) == 14
    assert io["X5"] == ("X005", "C2")
    assert io["Y6"] == ("Y006", "C4")
    for code, pins in (
        ("8042543", {"3", "4"}),
        ("GS21-10P5", {"U/T1", "V/T2", "W/T3"}),
        ("SV2A-2040", {"U", "V", "W"}),
    ):
        part = by_code[code]
        assert not part.complete
        assert {t.pin for t in part.terminals} == pins


def test_replacement_has_no_implicit_pin_mapping(tmp_path, monkeypatch):
    service = Panodraw(Workspace(tmp_path))
    old, new = [p for p in library().parts if p.manufacturer == "Finder"][:2]

    def request(p):
        return dict(
            manufacturer=p.manufacturer,
            order_code=p.order_code,
            revision=p.document.revision,
            document_sha256=p.document.sha256,
        )

    def compare(*links, source=new, target=old):
        args = dict(
            part=request(source),
            replacement=dict(target=request(target), links=list(links)),
        )
        return invoke(service, "catalog", json.dumps(args).encode())

    def link(a, b):
        return dict(
            old=dict(connector="socket", pin=a), new=dict(connector="socket", pin=b)
        )

    assert compare()["reason"] == "MISSING_FILE"
    monkeypatch.setattr(parts, "check_document", lambda *_: ("PASS", "TEST_ONLY"))
    result = compare()
    assert result["status"] == "FAIL" and not result["links"]
    assert result["role_shortage"] == {"NC": 1, "common": 1, "NO": 1}
    assert not result["project_changed"] and not result["replacement_approved"]
    assert len(result["unmapped"]) == 8
    assert "ROLE_MISMATCH" in compare(link("12", "14"))["findings"]
    assert "NEW_MISSING" in compare(link("21", "21"))["findings"]
    assert "ENDPOINT_REUSED" in compare(link("11", "11"), link("21", "11"))["findings"]
    partial = next(p for p in library().parts if p.family == "valve")
    unknown = compare(link("A1", "A1"), source=partial, target=partial)
    assert unknown["status"] == "NOT_RUN"
    assert "NEW_UNVERIFIED" in unknown["findings"]
    assert "FAMILY_MISMATCH" in compare(target=partial)["findings"]
    split = compare(link("11", "11"), link("14", "24"), source=old, target=new)
    assert "SPLIT_FUNCTION_GROUP" in split["findings"]
    assert "ROLE_MISMATCH" not in split["findings"]
    merged = compare(link("11", "11"), link("24", "14"), source=new, target=new)
    assert "MERGED_FUNCTION_GROUPS" in merged["findings"]


def test_feedthrough_does_not_allow_swapping_plug_and_screw(tmp_path, monkeypatch):
    service = Panodraw(Workspace(tmp_path))
    discovery = service.catalog(query="8042543")["parts"][0]
    assert not {"terminals", "scope", "unknowns"}.intersection(discovery)
    block = next(p for p in library().parts if p.order_code == "ZL-RTB20-1")
    part = parts.PartRequest(
        manufacturer=block.manufacturer,
        order_code=block.order_code,
        revision=block.document.revision,
        document_sha256=block.document.sha256,
    )
    monkeypatch.setattr(parts, "check_document", lambda *_: ("PASS", "TEST_ONLY"))
    old = [parts.Endpoint(connector=t.connector, pin=t.pin) for t in block.terminals]
    x = parts.Endpoint(connector="P1", pin="15")
    y = parts.Endpoint(connector="P2", pin="B1")
    swap = {x: y, y: x}
    request = parts.Replacement(
        target=part, links=[parts.ProposedLink(old=p, new=swap.get(p, p)) for p in old]
    )
    report = service.catalog(part=part, replacement=request)
    assert report["status"] == "FAIL"
    assert report["findings"] == ["ROLE_MISMATCH"]
    assert sum(bool(row["findings"]) for row in report["links"]) == 2

"""Regression checks at the workspace boundary, using isolated project copies."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from panodraw_mcp import output
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, file_digest


def test_two_clients_number_the_same_revision_once(active):
    service, _, status = active
    sync = Barrier(2, timeout=10)

    def allocate():
        client = Panodraw(Workspace(service.workspace.root))
        sync.wait()
        try:
            return client.numbering(status["id"], status["model_sha256"])[
                "model_sha256"
            ]
        except ValueError as error:
            assert str(error) == "STALE_MODEL"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(allocate) for _ in range(2)]
        answers = [c.result() for c in calls]
    current, sha = service.workspace.read(status["id"])
    assert answers.count(None) == 1 and sha in answers
    assert current.revision == status["revision"] + 1
    assert current.parent == status["model_sha256"]


def test_incomplete_export_cannot_replace_a_verified_build(active, monkeypatch):
    service, _, status = active
    pid = status["id"]
    sha = service.numbering(pid, status["model_sha256"])["model_sha256"]
    service.drawing(pid, "build", "prior", sha)
    folder = service.workspace.build_path(pid, "prior")

    def snapshot():
        return {p: file_digest(p) for p in folder.rglob("*") if p.is_file()}

    before = snapshot()
    original = output.make_dxf

    def interrupted(path, page):
        original(path, page)
        assert path.stat().st_size > 0
        raise OSError("simulated interruption after DXF")

    with monkeypatch.context() as change:
        change.setattr(output, "make_dxf", interrupted)
        with pytest.raises(OSError, match="after DXF"):
            service.drawing(pid, "build", "new", sha)
    assert not service.workspace.build_path(pid, "new").exists()
    assert not list(folder.parent.glob(".stage-*"))
    assert snapshot() == before
    assert service.verify(pid, "prior")["status"] == "PASS"
    service.drawing(pid, "build", "new", sha)
    assert service.verify(pid, "new")["status"] == "PASS"


@pytest.mark.parametrize("address", ["\u04251", "\uff381", "X\u200b1"])
def test_confusable_plc_address_is_not_assigned(active, address):
    service, call, status = active
    p, sha = service.workspace.read(status["id"])
    ch = p.channels[0].model_dump(mode="json")
    ch.update(address=address, address_source="assignment")
    with pytest.raises(ValueError, match="INVALID_CHANNEL_ADDRESS"):
        call(
            "design",
            project_id=p.id,
            expected_sha256=sha,
            commands=[
                dict(
                    op="upsert",
                    table="sources",
                    record=dict(
                        id="assignment",
                        kind="user_decision",
                        title="Map",
                        reference="test",
                    ),
                ),
                dict(op="upsert", table="channels", record=ch),
            ],
        )
    assert service.workspace.read(p.id)[1] == sha

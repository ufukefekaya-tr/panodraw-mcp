import asyncio
import os
import subprocess
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes

INTENT = dict(
    id="unit",
    text="Konveyör tahriki ve haberleşme",
    source="request",
    families=["direct_start", "network"],
)
SOURCE = dict(
    id="request",
    kind="user_decision",
    title="Machine owner",
    reference="Operator request 1",
)
ANSWER = dict(
    question="holding", source="request", value="Stop before restart", confirmed=True
)
ADD = dict(op="request", intent=INTENT)
ANSWER_BATCH = dict(op="answers", intent_id="unit", answers=[ANSWER])
PROJECT = dict(project_id="test-machine")
CREATE = dict(
    **PROJECT, operation="create", title="Line", document="BR-1", project_version="v2"
)
COMMANDS = [dict(op="upsert", table="sources", record=SOURCE), ADD]


def test_proposal_read_only_and_invalid_answers_are_atomic(tmp_path):
    service = Panodraw(Workspace(tmp_path))
    initial = service.project(**CREATE)

    def call(name, **args):
        return invoke(service, name, json_bytes(dict(**PROJECT, **args)))

    def send(state, commands):
        return call("design", expected_sha256=state["model_sha256"], commands=commands)

    preview = call("requirements", propose=INTENT)["proposal"]
    assert (
        "network" in preview["proposed_functions"] and "holding" in preview["questions"]
    )
    assert service.workspace.read(PROJECT["project_id"])[1] == initial["model_sha256"]
    current = send(initial, COMMANDS)
    assert current["counts"]["devices"] == 0
    assert "unit/holding" in current["open_requirements"]
    with pytest.raises(ValueError, match="STALE_MODEL"):
        send(initial, [ANSWER_BATCH])
    for bad in [dict(ANSWER, question="bad"), dict(ANSWER, source="absent"), ANSWER]:
        with pytest.raises(ValueError):
            send(current, [dict(ANSWER_BATCH, answers=[ANSWER, bad])])
        assert (
            service.workspace.read(PROJECT["project_id"])[1] == current["model_sha256"]
        )
    pending = send(
        current,
        [
            dict(
                ANSWER_BATCH,
                answers=[
                    dict(ANSWER, value="Unknown"),
                    dict(ANSWER, question="safety", deferred=True),
                ],
            )
        ],
    )
    assert {"unit/holding", "unit/safety"} <= set(pending["open_requirements"])
    changed = send(pending, [ANSWER_BATCH])
    assert "unit/holding" not in changed["open_requirements"]
    assert "unit/safety" in changed["open_requirements"]
    assert call("revision", operation="diff", older_sha256=current["model_sha256"])[
        "briefs_changed"
    ]
    assert not changed["construction_release"]
    with pytest.raises(ValueError, match="ANSWER_EVIDENCE_REQUIRED"):
        send(
            changed,
            [dict(op="upsert", table="sources", record=dict(SOURCE, kind="synthetic"))],
        )
    assert call("requirements")["briefs"][0]["engineering_qualification"] == "NOT_RUN"


def test_restart_mcp_cli_mcp(tmp_path):
    env = {**os.environ, "PYTHONUTF8": "1"}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "panodraw_mcp.server", "--workspace", str(tmp_path)],
        env=env,
        cwd=str(tmp_path),
    )

    async def session(create):
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            if create:
                initial = await client.call_tool("project", CREATE)
                response = await client.call_tool(
                    "design",
                    dict(
                        **PROJECT,
                        expected_sha256=initial.structuredContent["model_sha256"],
                        commands=COMMANDS,
                    ),
                )
            else:
                response = await client.call_tool("requirements", PROJECT)
            assert not response.isError, response
            return response.structuredContent

    initial = asyncio.run(session(True))
    answers = [
        ANSWER,
        dict(ANSWER, question="safety", value="BİLİNMİYOR"),
        dict(ANSWER, question="motor", value="TBD."),
        dict(ANSWER, question="endpoints", value="henüz bilinmiyor"),
        dict(ANSWER, question="supply", confirmed=False),
        dict(ANSWER, question="starter", value="beklemede"),
        dict(ANSWER, question="network", value="tbc"),
    ]
    subprocess.run(
        [
            sys.executable,
            "-m",
            "panodraw_mcp.cli",
            "--workspace",
            str(tmp_path),
            "design",
            "--stdin",
        ],
        input=json_bytes(
            dict(
                **PROJECT,
                expected_sha256=initial["model_sha256"],
                commands=[dict(ANSWER_BATCH, answers=answers)],
            )
        ),
        cwd=tmp_path,
        env=env,
        check=True,
    )
    result = asyncio.run(session(False))
    brief = result["briefs"][0]
    assert sorted(brief["answers"], key=lambda row: row["question"]) == sorted(
        [dict(a, deferred=False) for a in answers], key=lambda row: row["question"]
    )
    assert {"safety", "motor", "endpoints", "supply"} <= set(brief["questions"])
    assert brief["state"] == "INPUT_NEEDED"
    assert "holding" not in brief["questions"] and "safety" in brief["questions"]
    assert result["model_sha256"] != initial["model_sha256"]
    assert {"starter", "network"} <= set(brief["questions"])


@pytest.mark.parametrize(
    "value",
    ["BİLİNMİYOR", "TBD.", "henüz bilinmiyor", "beklemede", "tbc", "...", "T.B.C."],
)
def test_bulk_placeholder_never_resolves_request(tmp_path, value):
    service = Panodraw(Workspace(tmp_path))
    status = service.project(**CREATE)
    payload = dict(**PROJECT, expected_sha256=status["model_sha256"], commands=COMMANDS)
    current = invoke(service, "design", json_bytes(payload))
    topics = service.requirements(**PROJECT)["briefs"][0]["questions"]
    answers = [dict(ANSWER, question=k, value=value) for k in topics]
    payload.update(
        expected_sha256=current["model_sha256"],
        commands=[dict(ANSWER_BATCH, answers=answers)],
    )
    saved = invoke(service, "design", json_bytes(payload))
    assert saved["open_requirements"] == current["open_requirements"]
    assert service.requirements(**PROJECT)["briefs"][0]["state"] == "INPUT_NEEDED"

"""Deterministic questions for an intent structured by a local MCP client."""

import re
from typing import Annotated, Literal
from unicodedata import combining, normalize

from pydantic import Field

from .model import Key, Record, Text, index, required, unique

Family = Literal[
    "direct_start", "drive", "servo", "plc_io", "valve", "network", "custom"
]

# These are questions, not electrical ratings or assumed parts.
PLANS = {
    "direct_start": (
        [
            "power feed",
            "switched motor circuit",
            "start/stop control",
            "overload feedback",
        ],
        ["motor", "starter", "holding", "overload"],
    ),
    "drive": (
        ["drive input", "drive output", "motor", "control interface"],
        ["motor", "drive", "commands"],
    ),
    "servo": (
        ["axis power", "position feedback", "control interface"],
        ["motor", "drive", "feedback", "commands"],
    ),
    "plc_io": (
        ["I/O assignment", "field connections", "commons"],
        ["channels", "common", "field"],
    ),
    "valve": (
        ["output interface", "actuator", "return"],
        ["actuator", "commands", "return"],
    ),
    "network": (["network segment", "port schedule"], ["network", "endpoints"]),
    "custom": (["explicit electrical graph"], ["devices", "endpoints"]),
}

QUESTIONS = {
    "supply": "Identify the supply and return or reference, voltage and current type.",
    "safety": "Identify required safety functions and their engineering evidence.",
    "protection": "Which protective devices and supporting design documents apply?",
    "motor": "Identify motors, phases, ratings and terminal documentation.",
    "starter": "Which switching devices, poles and coil supply are specified?",
    "holding": "Which start/stop, holding and restart behavior is required?",
    "overload": "Identify the overload function and its auxiliary contact behavior.",
    "drive": "Identify converter and port documentation.",
    "commands": "Identify command sources, enable logic and feedback.",
    "feedback": "Identify encoder, cable and feedback interface.",
    "channels": "Specify module, channels, direction, addresses and signal ranges.",
    "common": "Specify channel groups and common returns.",
    "field": "Identify field instruments, terminal strips and cables.",
    "actuator": "Identify actuator type and documented interface.",
    "return": "Specify the return path and terminal references.",
    "network": "Identify protocol, topology and cables.",
    "endpoints": "List expected port pairs and directions.",
    "devices": "Which devices and functions must be represented?",
}


class Intent(Record):
    id: Key
    text: Text
    source: Key
    families: Annotated[list[Family], Field(min_length=1)]


class Answer(Record):
    question: Key
    value: Text
    source: Key
    deferred: bool = False
    confirmed: bool = False

    def resolved(self):
        if not self.confirmed or self.deferred or "?" in self.value:
            return False
        folded = normalize("NFKD", self.value.casefold()).replace("ı", "i")
        plain = "".join(c for c in folded if not combining(c))
        words = re.findall(r"[a-z0-9]+", plain)
        if not words or set(words) & {
            "unknown",
            "unconfirmed",
            "unverified",
            "unspecified",
            "tbd",
            "tbc",
            "tba",
            "todo",
            "unsure",
            "undecided",
            "unresolved",
            "beklemede",
            "bekliyor",
            "sonra",
            "sonradan",
            "ertelendi",
            "bilinmez",
            "incelenmedi",
            "yapilmadi",
            "kararsiz",
            "onaylanmadi",
            "bilinmemektedir",
            "pending",
            "bilinmiyor",
            "bilinmemekte",
            "bilmiyorum",
            "belirsiz",
            "bekleniyor",
            "netlesmedi",
            "dogrulanmadi",
            "belirlenmedi",
            "eksik",
        }:
            return False
        return not re.search(
            r"\b(t b [acd]|n a|not (yet )?(known|confirmed|verified|specified|decided)|"
            r"to be (determined|confirmed|announced)|belli degil|net degil|bilgi yok|karar verilmedi)\b",
            " ".join(words),
        )


def questions(intent):
    unique(intent.families, "intent family")
    topics = ["supply", "protection", "safety"]
    for family in intent.families:
        topics.extend(PLANS[family][1])
    return {k: QUESTIONS[k] for k in dict.fromkeys(topics)}


class Brief(Record):
    intent: Intent
    answers: list[Answer] = Field(default_factory=list)

    def validate_for(self, project):
        sources = index(project, "sources")
        source = required(sources, self.intent.source, self.intent.id)
        if source.kind not in {"user_decision", "synthetic"}:
            raise ValueError("REQUEST_SOURCE_REQUIRED")
        topics = questions(self.intent)
        unique((a.question for a in self.answers), "answer")
        for a in self.answers:
            if a.question not in topics:
                raise ValueError(f"UNKNOWN_QUESTION {a.question}")
            evidence = required(sources, a.source, a.question)
            classes = (
                project.imported.source_classes | project.declarations.source_classes
            )
            if (
                evidence.kind not in {"user_decision", "manufacturer"}
                or classes.get(a.source) == "derived"
            ):
                raise ValueError(f"ANSWER_EVIDENCE_REQUIRED {a.question}")

    def pending(self):
        answered = {a.question for a in self.answers if a.resolved()}
        return {
            k: text for k, text in questions(self.intent).items() if k not in answered
        }

    def summary(self):
        return {
            **self.model_dump(mode="json"),
            "proposed_functions": {k: PLANS[k][0] for k in self.intent.families},
            "questions": self.pending(),
            "engineering_qualification": "NOT_RUN",
            "state": "INPUT_NEEDED" if self.pending() else "ANSWERS_RECORDED",
        }


def pending_ids(project):
    return [
        f"{b.intent.id}/{q}"
        for b in getattr(project, "briefs", [])
        for q in b.pending()
    ] + [
        f"{s.request.id}/direct_start_review"
        for s in getattr(project, "direct_starts", [])
        if not s.current(project)
    ]

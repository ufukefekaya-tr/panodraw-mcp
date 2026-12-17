# Direct starting from an empty project

Use `direct_start/v1` for independent three-phase motors with hardwired DC
control. Each branch has a stop contact and an overload permissive in
series, momentary start, a parallel seal-in contact belonging to the same
contactor, and a coil. Tripping the local overload removes the seal.
The starter does not implement reversing, mutual exclusion between motors,
emergency stopping or a safety controller.

## From a request to a model

1. Create a project with `project_version="v2"`. The client structures the
   description as a `direct_start` intent and stores its actual source with
   `design`. Record the intent with `op="request"`.
2. Read `requirements`. Collect the supply, protection, motor, starter,
   holding, overload and safety decisions. Use `op="answers"` with source
   IDs. Keep unresolved items deferred. Only record confirmed answers when
   the source supports them. Reopen the project to recover current answers.
3. Inspect `catalog` with `query="direct_start"`. Use the typed command below
   only when the separate design inputs match the decisions. Free text is
   retained for review. The server cannot prove that a number in prose
   agrees with the corresponding field.
4. Submit the command in `design.commands` with the current model hash.
   Run `numbering` for new wires. Validate connectivity, build the drawing
   with the latest hash, then verify the actual files.

This illustrative input requires an existing intent and user decision.
Each list entry represents one independent branch. The client supplies
the voltage values and protection types. `power_v` is line-to-line AC.

```json
{
  "op": "direct_start",
  "request": {
    "version": "direct_start/v1",
    "id": "area7",
    "intent_id": "agitators",
    "source": "process",
    "enclosure": "main",
    "field": "zone",
    "power_supply_tag": "G1",
    "control_supply_tag": "G2",
    "power_v": 400,
    "control_v": 24,
    "branches": [
      {
        "id": "mix",
        "title": "Mixing",
        "number": 2,
        "protection": "breaker",
        "control_protection": "fuse"
      }
    ]
  }
}
```

Stable group and branch IDs identify generated objects. The branch number
seeds display tags. Reordering the input does not renumber the group.
A repeated ID fails atomically. The generator adds groups and never
replaces an existing group in place. The four field terminations carry
the three phase conductors and PE. Pin labels describe their function.
Manufacturer terminals, ratings, wire sizes, safety functions, upstream
distribution capacity and assembly approval require project evidence.

## Checking a revision

`requirements.direct_starts` retains the request, its decision digest and
the winding references. Changed answers or source records mark the old
decision for review. Existing wiring stays visible. Restoring the earlier
decision restores the matching digest. A change to the intended circuit
requires an explicit engineering revision.

`DIRECT_START_CIRCUITS` checks physical continuity, expected mechanisms
and protection paths. The holding test also exercises start, stop, trip,
reset and loss of supply. The bypass detector conservatively considers
external contacts potentially conductive together. Mechanically exclusive
external contacts may require independent analysis. A connectivity pass
does not establish electrical qualification.

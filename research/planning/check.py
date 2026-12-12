"""Check planned integration order and declared contract coverage offline."""
import csv
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
PLAN = DOCS / "specifications/IMPLEMENTATION.md"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def tokens(cell):
    return [] if cell == "-" else cell.split()


def validate(plan, actions, requirements, designs, tests):
    scheduled = set()
    covered = set()
    owners = {}
    rows = [line for line in plan.splitlines() if line.startswith("| TASK-")]
    require(rows, "Missing implementation rows")
    for line in rows:
        task, deps, req, des, checks, routes = [value.strip() for value in line.strip("|").split("|")]
        require(re.fullmatch(r"TASK-\d+", task) and task not in scheduled, f"Invalid task {task}")
        require(f"### {task} ·" in plan or f"**{task}**" in plan, f"Missing acceptance for {task}")
        require(deps and routes and (bool(scheduled) == (deps != "-")), f"Disconnected task {task}")
        require(set(tokens(deps)) <= scheduled, f"Missing or out-of-order dependency for {task}")
        for cell, known in [(req, requirements), (des, designs), (checks, tests)]:
            require(tokens(cell) and set(tokens(cell)) <= known, f"Invalid references in {task}: {cell}")
        covered.update(tokens(req))
        for action in tokens(routes):
            require(action in actions, f"Unknown action {action}")
            require(action not in owners, f"Duplicate assignment for {action}")
            owners[action] = task
        scheduled.add(task)
    require(covered == requirements, f"Missing requirements: {sorted(requirements - covered)}")
    require(owners.keys() == actions, f"Unassigned actions: {sorted(actions - owners.keys())}")
    return len(scheduled), len(covered), len(owners)


if __name__ == "__main__":
    with (DOCS / "06-security/ACTIONS.csv").open(encoding="utf-8") as stream:
        actions = [row["action"] for row in csv.DictReader(stream)]
    require(len(actions) == len(set(actions)), "Duplicate action in matrix")
    requirements = set(re.findall(r"REQ-\d+", (DOCS / "00-project/PRD.md").read_text()))
    sources = [p for p in DOCS.rglob("*.md") if p not in {PLAN, DOCS / "STATUS.md", DOCS / "README.md"}]
    corpus = "\n".join(path.read_text() for path in sources)
    designs = set(re.findall(r"DES-\d+", corpus))
    tests = set(re.findall(r"TEST-\d+[ab]?\b", corpus))
    plan = PLAN.read_text()
    inputs = (set(actions), requirements, designs, tests)
    counts = validate(plan, *inputs)
    # Exercise the checker with in-memory changes only.
    for original, replacement, reason in [
        ("guest.start ", "", "Unassigned actions"),
        ("guest.start ", "guest.start guest.start ", "Duplicate assignment"),
        ("| TASK-29 | TASK-28 |", "| TASK-29 | TASK-30 |", "Missing or out-of-order"),
        ("REQ-25 ", "", "Missing requirements"),
        ("TEST-50 ", "TEST-unknown ", "Invalid references"),
    ]:
        altered = plan.replace(original, replacement)
        require(altered != plan, f"Stale negative fixture for {reason}")
        try:
            validate(altered, *inputs)
        except ValueError as error:
            require(str(error).startswith(reason), str(error))
        else:
            raise ValueError(f"Invalid plan accepted: {reason}")
    print("PASS: five invalid plans rejected")
    print("PASS: %d ordered tasks, %d requirements, %d unique action assignments" % counts)

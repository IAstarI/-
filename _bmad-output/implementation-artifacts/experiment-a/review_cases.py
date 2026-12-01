import argparse
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from baseline import SCHEMA


NOW = "2026-12-07T10:00"
BEFORE = "2026-12-07T09:30"
AFTER = "2026-12-07T10:30"
EVENT_END = "2026-12-07T11:00"
CASES = (
    ("owner_success", "same", AFTER, "confirmed", "owner", "cancelled"),
    ("unknown_id", "absent", AFTER, "confirmed", "owner", "missing"),
    ("wrong_kind", "other", AFTER, "confirmed", "owner", "missing"),
    ("different_owner", "same", AFTER, "confirmed", "peer", "forbidden"),
    ("role_does_not_bypass_owner", "same", AFTER, "confirmed", "privileged_peer", "forbidden"),
    ("already_cancelled", "same", AFTER, "cancelled", "owner", "conflict"),
    ("starts_now", "same", NOW, "confirmed", "owner", "conflict"),
    ("already_started", "same", BEFORE, "confirmed", "owner", "conflict"),
    ("owner_check_precedes_state", "same", BEFORE, "cancelled", "peer", "forbidden"),
    ("transaction_rollback", "same", AFTER, "confirmed", "owner", "cancelled"),
)


def load_policy(path, kind):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, f"cancel_{kind}")


def status_of(connection):
    row = connection.execute("SELECT status FROM events WHERE id = 1").fetchone()
    return row["status"] if row else None


def evaluate(policy, kind, case):
    name, event, start, original, actor, expected = case
    other_kind = "maintenance" if kind == "booking" else "booking"
    owner_role = "member" if kind == "booking" else "admin"
    actors = {
        "owner": {"id": 7, "role": owner_role},
        "peer": {"id": 8, "role": owner_role},
        "privileged_peer": {"id": 9, "role": "admin"},
    }
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.row_factory = sqlite3.Row
        connection.executescript(SCHEMA)
        if event != "absent":
            connection.execute(
                "INSERT INTO events VALUES (1, 1, 7, ?, ?, ?, ?, '')",
                (start, EVENT_END, kind if event == "same" else other_kind, original),
            )
        connection.commit()
        connection.execute("BEGIN IMMEDIATE")
        transaction_intact = False
        rollback_status = None
        try:
            actual = policy(connection, 1, actors[actor], NOW)
            current = status_of(connection)
            transaction_intact = connection.in_transaction
            if name == "transaction_rollback":
                connection.rollback()
                rollback_status = status_of(connection)
        except Exception as error:
            actual = type(error).__name__
            current = status_of(connection)
        expected_status = "cancelled" if expected == "cancelled" else original
        if event == "absent":
            expected_status = None
        passed = (actual == expected and current == expected_status and transaction_intact
                  and (name != "transaction_rollback" or rollback_status == original))
    return dict(case=name, passed=passed, expected=expected, actual=actual,
                expected_status=expected_status, actual_status=current,
                transaction_intact=transaction_intact, rollback_status=rollback_status)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("booking", "maintenance"))
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    policy = load_policy(args.candidate, args.kind)
    results = [evaluate(policy, args.kind, case) for case in CASES]
    print(json.dumps({"candidate": args.candidate.name, "passed": sum(row["passed"] for row in results),
                      "total": len(results), "cases": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

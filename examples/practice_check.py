"""Read back a fresh practice project using public commands. Never acknowledge it."""

import argparse
import json
import subprocess
from pathlib import Path

from kerkizo.i18n import tr


def check(unit, edited):
    def read(name, *args):
        result = subprocess.run(
            [Path(__file__).resolve().parents[1] / "kerkizo", name, unit, *args],
            capture_output=True,
        )
        if result.returncode:
            raise SystemExit(
                tr(
                    "Cannot read the unit. Check the path printed at the start of the exercise."
                )
            )
        return json.loads(result.stdout)

    context = read("handoff", "--context", "--human-changes")
    h = context["handoff"]
    identity = h["identity"]
    if (identity["project_id"], identity["unit_id"], identity["edition_id"]) != (
        "rain",
        "main",
        "demo",
    ):
        raise SystemExit(tr("Select the rain/main/demo practice project."))
    manual = context["changes"]
    if (
        manual["base"] != h["base"]
        or manual["checkpoint"]["token"] != h["checkpoint"]["token"]
    ):
        raise SystemExit(tr("Saved state changed during the check. Try again."))
    missing = [key for group in h["unanswered"] for key in group["unanswered_ids"]]
    answered = [a["item_id"] for a in h["answers"]]
    print(
        tr(
            "rain/main · Notices {notices} · Answers {answers} · Unanswered {pending} · Comments {comments} · Manual patches {patches}"
        ).format(
            notices=len(context["notices"]),
            answers=len(answered),
            pending=len(missing),
            comments=len(context["comments"]),
            patches=len(manual["patches"]),
        )
    )
    problems = []
    if len(context["notices"]) != 1:
        problems.append(tr("Check the path printed at the start of the exercise."))
    if answered != ["rain"] or missing != ["tone"]:
        problems.append(tr("Answer only the first question and save the project."))
    if len(h["comments"]) != 1 or len(context["comments"]) != 1:
        problems.append(tr("Register one comment and save the project."))
    if bool(manual["patches"]) != edited:
        problems.append(
            tr("After a manual edit, apply and save it, then check with --edited.")
        )
    elif edited:
        events = [event for patch in manual["patches"] for event in patch["events"]]
        if (
            len(events) != 1
            or events[0]["track_id"] != "en"
            or events[0]["kinds"] != ["text"]
            or events[0]["before"]["text"] != "Let’s go home."
            or events[0]["after"]["text"] != "Let’s go home together."
        ):
            problems.append(
                tr(
                    "Check that only the second cue on the en track was edited as instructed."
                )
            )
    if problems:
        raise SystemExit("\n".join(problems))
    print(
        tr(
            "Practice save verified. Answers and comments remain pending until reviewed."
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unit", type=Path)
    parser.add_argument("--edited", action="store_true")
    args = parser.parse_args()
    check(args.unit, args.edited)

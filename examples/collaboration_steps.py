"""Standalone synthetic CLI exercise for walkthrough.py --collaboration."""

from copy import deepcopy
from hashlib import sha256


def exercise(cli, u, here):
    def snap():
        return u / cli("handoff", u)["snapshot_file"]

    def apply(p):
        result = cli("preview", u, p)["snapshot"]
        receipt = cli("apply", u, p)
        assert cli("open", u)["snapshot"] == result
        assert receipt["result"] == cli("handoff", u)["base"]

    # The prompt and the match criteria are specific to examples/ja.srt.
    def first(s, tid):
        (track,) = [t for t in s["tracks"] if t["track_id"] == tid]
        (cue,) = [
            c
            for c in track["cues"]
            if c["display"] == dict(start_ms=500, end_ms=1700)
            and c["lines"][0]["text"] == "雨だ。"
        ]
        return cue

    cli(
        "add-track",
        u,
        "--id",
        "alt",
        "--role",
        "candidate",
        "--language",
        "ja",
        "--clone",
        "ja",
        "--label",
        "Alternate transcript",
    )
    candidate = cli("open", u)["snapshot"]
    a, b = first(candidate, "ja"), first(candidate, "alt")
    assert a["cue_id"] != b["cue_id"]
    b["lines"][0]["text"] = "雨だよ。"
    apply(cli("diff", snap(), candidate))
    view = cli("compare-tracks", u, "ja", "alt", "--kind", "text")
    assert view["total"] == 1
    spec = dict(
        base=view["base"],
        source="alt",
        target="ja",
        source_ids=[b["cue_id"]],
        target_ids=[a["cue_id"]],
        fields=["text"],
        reason="Checked the sample line",
    )
    apply(cli("adopt", u, spec))
    cli("track-state", u, "alt", "archive")
    assert len(cli("tracks", u)["tracks"]) == 1
    print("Selected text and archived the candidate")
    original = snap()
    before = cli("open", u)["snapshot"]
    jobs = []
    for author in ("Proofreader", "Timer"):
        target = deepcopy(before)
        (cue,) = [c for c in target["tracks"][0]["cues"] if c["cue_id"] == a["cue_id"]]
        if author == "Proofreader":
            cue["lines"][0]["text"] = "雨だね。"
        else:
            cue["display"]["end_ms"] = 1750
        patch = cli("diff", original, target)
        patch["issues"][0]["reason"] = "Compared the sample range for " + author
        offer = cli("propose", original, patch, author)
        jobs.append(cli("offer", u, offer)["offer_id"])
    assert original == snap()
    for oid in jobs:
        review = cli("proposals", u, oid)
        assert review["events"][0]["status"] == "clean"
        spec = dict(
            action="accept",
            reason="Checked wording and timing",
            offer_id=oid,
            token=review["token"],
        )
        apply(cli("proposal-plan", u, spec))
    assert all(
        v["state"] == "accept" for v in cli("handoff", u, "--brief")["proposals"]
    )
    print("Accepted independent timing and text proposals on the same base")
    path = here / "ja.srt"
    cli(
        "add-track",
        u,
        "--id",
        "titles",
        "--language",
        "ja",
        "--role",
        "other",
        "--content",
        "signs",
        "--srt",
        path,
    )
    rev = cli("handoff", u)["base"]["revision_id"]
    rows = []
    for tid in ("ja", "titles"):
        assert not any(cli("status", u, "--track", tid).values())
        result = cli("final", u, tid)
        rows.append(dict(track_id=tid, revision_id=rev, sha256=result["sha256"]))
    dest = u.parent / "combined.srt"
    cli("compose", u, dict(tracks=rows), dest, reject=True)
    assert not dest.exists()
    report = cli("compose", u, dict(tracks=rows, overlap="keep"), dest)
    assert report["sha256"] == sha256(dest.read_bytes()).hexdigest()
    reopened = cli("import", dest, "joined", "ja", "other")
    assert len(reopened["cues"]) == report["cues"] == 4
    cue = reopened["cues"][0]
    assert cue["display"]["end_ms"] == 1750 and cue["lines"][0]["text"] == "雨だね。"
    print("Composed four cues with pinned hashes and round-tripped the output")

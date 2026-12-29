"""Known answers for walkthrough.py --tracks, restricted to its two synthetic cues."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from kerkizo.i18n import tr


def exercise(cli, u, here):
    def context():
        return cli("handoff", u, "--brief")["handoff"]

    def snapshot():
        return u / context()["snapshot_file"]

    def apply(patch):
        expected = cli("preview", u, patch)["snapshot"]
        receipt = cli("apply", u, patch)
        assert receipt["result"] == context()["base"]
        assert cli("open", u)["snapshot"] == expected

    def finish(tid):
        report = cli("status", u, "--track", tid)
        assert not any(report.values())
        result = cli("final", u, tid)
        path = Path(result["file"])
        assert sha256(path.read_bytes()).hexdigest() == result["sha256"]
        return result

    assert [t["track_id"] for t in context()["tracks"]] == ["ja"]
    target = deepcopy(cli("open", u)["snapshot"])
    first = target["tracks"][0]["cues"][0]
    assert first["lines"][0]["text"] == "雨だ。"
    first["lines"][0]["text"] = "雨だね。"
    patch = cli("diff", snapshot(), target)
    patch["issues"][0].update(
        reason="Checked the final particle in the sample",
        certainty="confirmed",
        evidence=[dict(kind="agent", locator="training/rain/script")],
    )
    apply(patch)
    ja = finish("ja")
    print(tr("Japanese transcript registered, corrected and finalized"), ja["sha256"])
    en = cli("import", here / "en.srt", "en", "en", "translation", "ja")

    # Use reviewed text and both boundaries. Never infer a pair from its position.
    def locate(track, expected, start, end):
        (cue,) = [
            c
            for c in track["cues"]
            if c["display"] == dict(start_ms=start, end_ms=end)
            and c["lines"] == [dict(text=expected)]
        ]
        return cue["cue_id"]

    links = []
    for source, translation, start, end in [
        ("雨だね。", "Rain.", 500, 1700),
        ("もう帰ろう。", "Let’s go home.", 2000, 3700),
    ]:
        a = locate(target["tracks"][0], source, start, end)
        b = locate(en, translation, start, end)
        links.append(dict(source_ids=[a], target_ids=[b]))
    patch = cli(
        "add-track",
        u,
        en,
        "--links",
        links,
        "--base",
        context()["base"]["revision_id"],
        "--reason",
        "Checked both sample lines, times and links",
        "--preview",
    )
    apply(patch)
    cli("final", u, "en", reject=True)
    assert not any(cli("status", u, "--track", "ja").values())
    page = cli("pending", u, "--track", "en", "--evidence")
    assert page["total"] == len(links) and page["next_offset"] is None
    assert {ev["cue_id"] for ev in page["evidence"]} == {
        x["target_ids"][0] for x in links
    }
    for ev in page["evidence"]:
        assert (
            ev["links"][0] in links
            and ev["related"][0]["cue_id"] == ev["links"][0]["source_ids"][0]
        )
    decisions = dict(
        base=page["base"],
        issues=[
            dict(
                issue_id="checked",
                decision="keep",
                certainty="confirmed",
                reason="Compared the two pairs of lines and their display times",
                evidence=[dict(kind="agent", locator="training/rain/two-pairs")],
            )
        ],
        resolutions=[
            dict(row, action="reviewed", issue_id="checked") for row in page["items"]
        ],
    )
    apply(cli("decide", snapshot(), decisions))
    english = finish("en")
    print(tr("English SRT registered, reviewed and finalized"), english["sha256"])
    cli(
        "add-track",
        u,
        "--id",
        "es",
        "--language",
        "es",
        "--role",
        "translation",
        "--source",
        "ja",
        "--base",
        context()["base"]["revision_id"],
    )
    assert cli("pending", u, "--track", "es", "--flag", "untranslated")["total"] == 2
    assert finish("en")["sha256"] == english["sha256"]
    assert finish("ja")["sha256"] == ja["sha256"]
    print(
        tr("Empty Spanish track added. Both original outputs and fingerprints match.")
    )

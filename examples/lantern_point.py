"""Build the README listening exercise locally and print its temporary unit path."""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from kerkizo.api import core
from kerkizo.formats import digest, import_srt, stamp

LINES = [
    (780, 3550, "From here, the two lights look alike."),
    (4370, 6900, "The color tells you very little."),
    (7480, 10100, "Watch the gap between flashes."),
    (11180, 14780, "The light flashes every fifteen seconds."),
    (15780, 19000, "The one across the bay is faster."),
    (19740, 22340, "It flashes twice, then rests."),
    (23300, 25850, "That's how we tell them apart."),
]


def render(video, temp):
    image = Path(__file__).with_suffix(".png")
    inputs, filters = [], []
    for n, (start, _, text) in enumerate(LINES, 1):
        audio = temp / f"{n}.wav"
        subprocess.run(
            ["espeak-ng", "-v", "en-us", "-s", "154", "-w", audio, text], check=True
        )
        inputs.extend(["-i", audio])
        filters.append(f"[{n}:a]adelay={start}:all=1[voice{n}]")
    voices = "".join(f"[voice{i}]" for i in range(1, len(LINES) + 1))
    filters.append(f"{voices}amix=inputs={len(LINES)}:normalize=0,apad[sound]")
    still = ["-loop", "1", "-framerate", "15", "-i", image]
    sound = ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[sound]"]
    output = ["-t", "27", "-vf", "scale=1440:810", "-c:v", "libx264"]
    output += ["-pix_fmt", "yuv420p", "-preset", "veryfast", "-threads", "4"]
    output += ["-crf", "13", "-tune", "stillimage", "-c:a", "pcm_s16le"]
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            *still,
            *inputs,
            *sound,
            *output,
            video,
        ],
        check=True,
    )


def make_unit(root):
    project = root / "projects/lantern-point"
    unit = project / "units/main"
    for folder in ("state", "inputs", "reviews"):
        (unit / folder).mkdir(parents=True)
    (root / "workspace.toml").write_text(
        '[projects.lantern-point]\npath="projects/lantern-point"\nlayout="standard"\nread_only=false\n'
    )
    (project / "project.toml").write_text(
        'id="lantern-point"\nkind="film"\ntitle="Lantern Point"\n'
        'source_language="en"\ntarget_language="es"\n'
    )
    video = unit / "inputs/lantern-point.mkv"
    with TemporaryDirectory() as temp:
        render(video, Path(temp))
    fingerprint = digest(video)
    (unit / "inputs/manifest.md").write_text(fingerprint)
    (unit / "inputs/media.toml").write_text(
        f'path="{video.name}"\nedition_id="original"\nmedia_sha256="{fingerprint}"\n'
        "audio_index=0\nduration_ms=27000\n"
    )

    srt = "\n\n".join(
        f"{i}\n{stamp(start)} --> {stamp(end)}\n{text}"
        for i, (start, end, text) in enumerate(LINES, 1)
    )
    track = import_srt(srt.encode(), "en", "en", "transcript")
    core("start", unit, track)
    return unit, track["cues"]


def request_review(unit, cues):
    def question(i, kind, prompt, context):
        cue = cues[i]
        return dict(
            item_id=f"check{i}",
            kind=kind,
            prompt=prompt,
            context=context,
            cue_ids=[cue["cue_id"]],
            window=cue["display"],
        )

    listening = question(
        3,
        "listening",
        "How long is the gap between flashes?",
        "The two transcripts disagree. What do you hear after “every”?",
    )
    listening["options"] = [
        dict(option_id="short", text="Fifteen seconds"),
        dict(option_id="long", text="Fifty seconds"),
    ]
    translation = question(
        4,
        "translation",
        "Does “the one” refer to a second lighthouse?",
        "The draft says “el faro” (the lighthouse). Could this be “la luz” (the light)?",
    )
    timing = question(
        5,
        "timing",
        "Should the caption stay through the pause?",
        "The narrator pauses after “rests” before explaining how to tell the lights apart.",
    )
    core("ask", unit, [listening, translation, timing])
    core(
        "notice",
        unit,
        dict(
            title="First pass ready for review",
            body="I marked three places where the pictures or sound could change the translation.",
        ),
    )


if __name__ == "__main__":
    unit, cues = make_unit(Path(mkdtemp(prefix="kerkizo-lantern-")))
    request_review(unit, cues)
    print(unit)

# Third-party notices

The MIT license in `LICENSE` covers Kerkizo's own code and documentation.
Kerkizo 0.1.1 installs Python dependencies separately and uses libraries and
programs supplied by the operating system. The source release and Python
wheel do not bundle those dependencies. Each component retains its own
copyright and license.

## Playback, rendering and export

| Component | How Kerkizo uses it | License information |
| --- | --- | --- |
| [libmpv](https://github.com/mpv-player/mpv/blob/master/Copyright) | The desktop editor loads `libmpv.so.2` for playback. | mpv defaults to GPL-2.0-or-later. An LGPL-2.1-or-later build is possible with the appropriate configuration and dependencies. Check the installed package for the terms of that build. |
| [libass](https://github.com/libass/libass/blob/master/COPYING) | Kerkizo loads `libass.so.9` to measure rendered subtitles. | ISC, with additional notices for individual files. |
| [FFmpeg and ffprobe](https://ffmpeg.org/legal.html) | Kerkizo runs these programs to inspect media, extract audio and generate clips. | FFmpeg defaults to LGPL-2.1-or-later. Enabling GPL components changes the license of the resulting build. |
| [Fontconfig](https://www.freedesktop.org/wiki/Software/fontconfig/) | The editor calls `fc-match` to look up installed fonts. | Fontconfig's permissive license. Fonts have separate licenses. |

Some clip exports and examples require FFmpeg with [x264](https://www.videolan.org/developers/x264.html).
The renderer benchmark also supports [x265](https://www.videolan.org/developers/x265.html).
Check `ffmpeg -L` and `ffmpeg -buildconf` for the installed build.

If you distribute Kerkizo together with native libraries or executables,
review the licenses of the exact builds you ship. In particular, a GPL build
of libmpv may impose GPL obligations on the combined distribution. Include
the applicable notices and provide corresponding source where required.

## Python and desktop libraries

Kerkizo uses [Python](https://docs.python.org/3/license.html) (PSF-2.0 and
the additional notices in the Python distribution). The Linux editor uses
[GTK 4 and GDK](https://www.gtk.org/), [GLib and GIO](https://docs.gtk.org/glib/),
[Pango and PangoCairo](https://docs.gtk.org/Pango/) and
[PyGObject](https://pygobject.gnome.org/) under the GNU LGPL.
[Cairo](https://www.cairographics.org/) and
[Pycairo](https://pycairo.readthedocs.io/en/latest/) offer a choice of
LGPL 2.1 or MPL 1.1.

The tables below list the Python packages pinned in `uv.lock` for this release.

| Runtime package | License |
| --- | --- |
| [jsonschema 4.26.0](https://pypi.org/project/jsonschema/4.26.0/) | MIT |
| [attrs 26.1.0](https://pypi.org/project/attrs/26.1.0/) | MIT |
| [jsonschema-specifications 2025.9.1](https://pypi.org/project/jsonschema-specifications/2025.9.1/) | MIT |
| [referencing 0.37.0](https://pypi.org/project/referencing/0.37.0/) | MIT |
| [rpds-py 2026.9.1](https://pypi.org/project/rpds-py/2026.9.1/) | MIT |
| [typing-extensions 4.16.0](https://pypi.org/project/typing-extensions/4.16.0/) (Python 3.12) | PSF-2.0 |
| [NumPy 2.5.5](https://pypi.org/project/numpy/2.5.5/) | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |

NumPy wheels can include additional libraries. Consult the license files
in the installed NumPy distribution for the notices specific to that wheel.

## Build, development and examples

[uv and uv_build](https://github.com/astral-sh/uv) are available under
MIT or Apache-2.0. Kerkizo uses uv to set up the environment and uv_build
to build the Python package.

| Development package | License |
| --- | --- |
| [pytest 9.2.0](https://pypi.org/project/pytest/9.2.0/) | MIT |
| [iniconfig 2.3.1](https://pypi.org/project/iniconfig/2.3.1/) | MIT |
| [pluggy 1.7.0](https://pypi.org/project/pluggy/1.7.0/) | MIT |
| [packaging 26.4](https://pypi.org/project/packaging/26.4/) | Apache-2.0 OR BSD-2-Clause |
| [Pygments 2.21.0](https://pypi.org/project/pygments/2.21.0/) | BSD-2-Clause |
| [colorama 0.4.6](https://pypi.org/project/colorama/0.4.6/) (Windows only) | BSD-3-Clause |
| [Ruff 0.17.7](https://pypi.org/project/ruff/0.17.7/) | MIT |

The *Lantern Point* example uses [eSpeak NG](https://github.com/espeak-ng/espeak-ng#license-information)
(GPL-3.0-or-later) to synthesize speech on the user's machine. The example
includes an original illustration and script. It ships without speech data,
recordings or video.

Translation maintenance uses [GNU gettext](https://www.gnu.org/software/gettext/)
tools (GPL-3.0-or-later). Optional tests use
[Pillow](https://github.com/python-pillow/Pillow/blob/main/LICENSE) (MIT-CMU),
[xdotool](https://github.com/jordansissel/xdotool/blob/main/COPYRIGHT)
(BSD-3-Clause) and [IBus](https://github.com/ibus/ibus) (LGPL-2.1-or-later).

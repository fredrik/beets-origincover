"""Helpers that drive the real `beet` command against a throwaway library.

Every test gets its own BEETSDIR, library and source folders under pytest's
`tmp_path` (on the container's tmpfs). `beet` runs as a subprocess with that
folder as its working directory, so the plugin can only be found the way the
real setup finds it: through `pluginpath` in the config.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest
from mediafile import MediaFile

REPO = Path(__file__).resolve().parent.parent
# `ORIGINCOVER_PLUGIN` points the suite at another copy of the plugin (to
# check that the tests fail against a broken one).
PLUGIN = Path(
    os.environ.get("ORIGINCOVER_PLUGIN")
    or REPO / "beetsplug" / "origincover.py"
)
# The sibling plugin: `./dev` shows its checkout read-only at /originfile.
ORIGINFILE = Path("/originfile/beetsplug/originfile.py")

ORIGIN = "origin.yaml"
ORIGIN_TEXT = textwrap.dedent(
    """\
    Artist:         The Artist
    Name:           The Album
    Edition:        ~
    Edition year:   1999
    Media:          CD
    Catalog number: CAT 001
    Record label:   The Label
    Format:         FLAC
    """
)

# The parts of the real configuration that matter, minus the plugins that
# need the network.
CONFIG = """\
directory: {library}
library: {root}/library.db
plugins: [{plugins}]
pluginpath: [{pluginpath}]
ui:
  color: no
import:
  from_scratch: yes
{import_extra}
paths:
  default: $albumartist/%if{{$original_year,$original_year,$year}} - $album%aunique{{}}/$track $title
permissions:
  file: 644
  dir: 2755
fetchart:
  auto: {fetchart_auto}
  sources: [filesystem]
  cautious: no
zero:
  fields: [comments]
musicbrainz:
  extra_tags: [year, catalognum, media, label, albumdisambig]
originquery:
  origin_file: origin.yaml
  tag_patterns:
    media: '$.Media'
    year: '$."Edition year"'
    label: '$."Record label"'
    catalognum: '$."Catalog number"'
    albumdisambig: '$.Edition'
{extra}
"""


@pytest.fixture(scope="session")
def silence(tmp_path_factory) -> Path:
    """One second of silence as FLAC, made once with ffmpeg."""
    path = tmp_path_factory.mktemp("audio") / "silence.flac"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
         "anullsrc=r=8000:cl=mono", "-t", "1", str(path)],
        check=True,
    )
    return path


@dataclass
class Pictures:
    """Small real pictures. The three JPEGs differ in colour, so in bytes."""
    red: bytes
    green: bytes
    blue: bytes
    png: bytes


@pytest.fixture(scope="session")
def pics(tmp_path_factory) -> Pictures:
    folder = tmp_path_factory.mktemp("pictures")
    made = {}
    for name, colour in [("red.jpg", "red"), ("green.jpg", "green"),
                         ("blue.jpg", "blue"), ("yellow.png", "yellow")]:
        subprocess.run(
            ["magick", "-size", "64x64", f"xc:{colour}", str(folder / name)],
            check=True,
        )
        made[name] = (folder / name).read_bytes()
    pictures = Pictures(made["red.jpg"], made["green.jpg"], made["blue.jpg"],
                        made["yellow.png"])
    for jpeg in (pictures.red, pictures.green, pictures.blue):
        assert jpeg.startswith(b"\xff\xd8\xff")
    assert len({pictures.red, pictures.green, pictures.blue}) == 3
    assert pictures.png.startswith(b"\x89PNG")
    return pictures


class Beets:
    def __init__(self, root: Path, silence: Path, plugins: list[str]):
        self.root = root
        self.silence = silence
        self.library = root / "library"
        self.beetsdir = root / "beetsdir"
        self.plugindir = root / "plugins"
        # Where every `beet` run is told to put temporary files, so that
        # one left behind shows up in `outside()`.
        self.tmpdir = root / "tmp"
        for folder in (self.library, self.beetsdir, self.plugindir,
                       self.tmpdir):
            folder.mkdir(parents=True)
        # The plugins as they will be delivered: one file each, in a folder
        # that `pluginpath` names.
        shutil.copy(PLUGIN, self.plugindir / "origincover.py")
        if "originfile" in plugins:
            shutil.copy(ORIGINFILE, self.plugindir / "originfile.py")
        self.plugins = plugins
        self.env: dict = {}  # Added to the environment of every run.
        self.configure()
        # The first run on a new library migrates it and says so (a dozen
        # "Created database backup" lines): get that out of the way.
        self.run("ls")

    @property
    def carries_origin(self) -> bool:
        """Whether origin.yaml arrives in the library (originfile is on)."""
        return "originfile" in self.plugins

    def configure(self, plugins: list[str] | None = None, extra: str = "",
                  import_extra: str = "", pluginpath: bool = True,
                  fetchart_auto: bool = False) -> None:
        if plugins is None:
            plugins = self.plugins
        self.plugins = plugins
        (self.beetsdir / "config.yaml").write_text(
            CONFIG.format(
                library=self.library,
                root=self.root,
                plugins=", ".join(plugins),
                pluginpath=self.plugindir if pluginpath else "",
                extra=extra,
                import_extra=import_extra,
                fetchart_auto="yes" if fetchart_auto else "no",
            )
        )

    def run(self, *args: str, input: str = "", check: bool = True,
            warns: bool = False, env: dict | None = None,
            timeout: int = 60) -> subprocess.CompletedProcess:
        """Run `beet`, stdout and stderr together (the plugin's lines go to
        stderr). Unless told to expect it (`warns`), the plugin must not
        have said anything."""
        environ = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        environ["BEETSDIR"] = str(self.beetsdir)
        environ["TMPDIR"] = str(self.tmpdir)
        environ.update(self.env)
        environ.update(env or {})
        result = subprocess.run(
            ["beet", *args], input=input, env=environ, cwd=self.root,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            timeout=timeout,  # A hang must fail the test, not stall it.
        )
        if check:
            assert result.returncode == 0, result.stdout
            assert "Traceback" not in result.stdout, result.stdout
            assert warns == ("origincover:" in result.stdout), result.stdout
        return result

    def import_(self, *args: str, quiet: bool = True,
                **kwargs) -> subprocess.CompletedProcess:
        """Import as-is, quietly like the unattended service: nothing in a
        test may reach MusicBrainz."""
        return self.run(
            "import", "-A", *(["-q"] if quiet else []), *args, **kwargs
        )

    # Making music and pictures.

    def track(self, path: Path, **tags) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.silence, path)
        mf = MediaFile(path)
        for key, value in tags.items():
            setattr(mf, key, value)
        mf.save()
        return path

    def put(self, folder: Path, name: str, data: bytes) -> Path:
        """A picture (or any file) in a folder, under any name."""
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def album(self, name: str = "The Album", artist: str = "The Artist",
              tracks: int = 2, origin: str | None = ORIGIN_TEXT,
              folder: str | None = None, year: int = 1999,
              files: dict[str, bytes] | None = None, **tags) -> Path:
        """An album folder to import: an origin.yaml unless told not to, and
        `files` (name -> bytes) next to the audio."""
        folder_path = self.root / "incoming" / (folder or name)
        for n in range(1, tracks + 1):
            self.track(
                folder_path / f"{n:02} Track {n}.flac",
                artist=artist, albumartist=artist, album=name,
                title=f"Track {n}", track=n, tracktotal=tracks, year=year,
                **tags,
            )
        if origin is not None:
            (folder_path / ORIGIN).write_text(origin)
        for filename, data in (files or {}).items():
            self.put(folder_path, filename, data)
        return folder_path

    def discs(self, parent: Path, name: str = "Double",
              folders: tuple[str, ...] = ("CD 1", "CD 2")) -> Path:
        """Disc folders with two tracks each, in `parent`; one album."""
        for disc, folder in enumerate(folders, start=1):
            for n in (1, 2):
                self.track(
                    parent / folder / f"{n:02} Track.flac",
                    artist="The Artist", albumartist="The Artist",
                    album=name, title=f"Track {disc}-{n}", track=n,
                    tracktotal=2, disc=disc, disctotal=len(folders),
                    year=1999,
                )
        return parent

    # Looking at the library.

    def tree(self, top: Path | None = None) -> list[str]:
        top = top or self.library
        return sorted(
            str(p.relative_to(top)) + ("/" if p.is_dir() else "")
            for p in top.rglob("*")
        )

    def album_dir(self, artist: str = "The Artist",
                  album: str = "1999 - The Album") -> Path:
        return self.library / artist / album

    def artpaths(self, *query: str) -> list[str]:
        """What `beet ls -a -f '$artpath'` says: one line per album, empty
        for an album without a cover."""
        out = self.run("ls", "-a", "-f", "$artpath", *query).stdout
        return out.splitlines()

    def outside(self) -> set[str]:
        """Every name under the tmp root except the library, its database
        and beets' own state: what an import must not add to."""
        names = set()
        for path in self.root.rglob("*"):
            rel = path.relative_to(self.root)
            if (rel.parts[0] == "library"
                    or rel.parts[0].startswith("library.db")
                    or "__pycache__" in rel.parts
                    or rel == Path("beetsdir/state.pickle")):
                continue
            names.add(str(rel))
        return names


# The plugin on its own, and in the company it keeps in the real config:
# the same plugins in the same order, without the two that need the network
# (musicbrainz, lastgenre), and with `originfile` only where it can be had.
ALONE = ["origincover"]
REAL = [
    p for p in ["scrub", "zero", "info", "edit", "fetchart", "ftintitle",
                "originquery", "originfile", "origincover", "unimported",
                "permissions"]
    if p != "originfile" or ORIGINFILE.exists()
]


@pytest.fixture(params=[ALONE, REAL], ids=["alone", "real"])
def beets(request, tmp_path, silence) -> Beets:
    return Beets(tmp_path, silence, request.param)


@pytest.fixture
def make_beets(tmp_path, silence):
    """For a test that needs libraries of its own making."""
    def make(name: str, plugins: list[str]) -> Beets:
        return Beets(tmp_path / name, silence, plugins)
    return make


def snapshot(folder: Path) -> dict:
    """Everything about a folder that an import must leave alone: names,
    contents, modes and modification times (not access times)."""
    out = {}
    for path in [folder, *sorted(folder.rglob("*"))]:
        st = path.lstat()
        try:
            content = None if path.is_dir() else path.read_bytes()
        except OSError:  # A file the test made unreadable.
            content = None
        out[str(path.relative_to(folder))] = (
            oct(st.st_mode), st.st_mtime_ns, content,
            os.readlink(path) if path.is_symlink() else None,
        )
    return out


def mode(path: Path) -> int:
    return path.stat().st_mode & 0o7777

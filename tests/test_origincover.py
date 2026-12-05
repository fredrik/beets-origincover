"""The plugin, driven through the real `beet` of the development container.

Every test that takes the `beets` fixture runs twice: with `origincover` as
the only plugin, and with the plugins of the real configuration around it
(`permissions`, `scrub`, `zero`, `originquery` and, when the container has
it, `originfile` among them).

Every import goes through `do_import`, which also checks that the folder
imported from and everything else outside the library is as it was.
"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest
from conftest import (
    ALONE, ORIGIN, ORIGIN_TEXT, ORIGINFILE, REAL, REPO, mode, snapshot,
)

OLD = 1_000_000_000  # A date in 2001, to tell a kept file from a new one.
AUDIO = ["01 Track 1.flac", "02 Track 2.flac"]
DOUBLE = ["01 Track 1-1.flac", "01 Track 2-1.flac",
          "02 Track 1-2.flac", "02 Track 2-2.flac"]
ARTIST_ALBUM = "The Artist - The Album"


def stamp(path, when=OLD):
    os.utime(path, (when, when))
    return path


# Things to look at.


def expected(beets, audio, cover=False, origin=True):
    """What an album folder in the library holds, and nothing else."""
    names = list(audio)
    if cover:
        names.append("cover.jpg")
    if origin and beets.carries_origin:
        names.append(ORIGIN)
    return sorted(names)


def assert_cover(beets, folder, data, audio=AUDIO, origin=True,
                 album="The Album"):
    """The album has `cover.jpg` in `folder`: the source's bytes, mode 0644,
    the album's `artpath`, and nothing else in the folder but the audio
    (and the origin file)."""
    cover = folder / "cover.jpg"
    assert cover.is_file() and not cover.is_symlink()
    assert cover.read_bytes() == data
    assert mode(cover) == 0o644
    assert beets.artpaths(f"album:{album}") == [str(cover)]
    assert beets.tree(folder) == expected(beets, audio, True, origin)


def assert_no_cover(beets, folder, audio=AUDIO, origin=True,
                    album="The Album"):
    assert beets.artpaths(f"album:{album}") == [""]
    assert beets.tree(folder) == expected(beets, audio, False, origin)


def do_import(beets, source, *args, **kwargs):
    """Import `source`, and check what no import may change: the source
    folder (contents, names, modes, modification times), everything outside
    the library, and the album folders (no `.origincover-*` left)."""
    before, names = snapshot(source), beets.outside()
    result = beets.import_(*args, str(source), **kwargs)
    assert snapshot(source) == before
    assert beets.outside() == names
    assert not [p for p in beets.tree() if ".origincover" in p]
    return result


def said(beets, out):
    """What a quiet import prints besides the folder it is working on: the
    plugin's lines, and nothing else is to be there."""
    return [line for line in out.splitlines()
            if not line.startswith(str(beets.root / "incoming"))]


def plugin_lines(out):
    return [line for line in out.splitlines() if "origincover:" in line]


def no_cover_line(folder, found=None, album=ARTIST_ALBUM):
    line = f"origincover: no cover for {album}: no picture that counts in {folder}"
    return line + (f" (found: {found})" if found else "")


@pytest.fixture
def album(beets, pics):
    """The album imported, with a red `cover.jpg`; returns its folder in the
    library. The first download is changed afterwards, so that nothing can
    find a cover there by accident."""
    source = beets.album(files={"cover.jpg": pics.red})
    do_import(beets, source)
    folder = beets.album_dir()
    assert_cover(beets, folder, pics.red)
    shutil.rmtree(source)
    return folder


# Loading.


def test_loads_as_a_single_file_through_pluginpath(beets):
    """`beet` runs outside the repo and without PYTHONPATH, so `pluginpath`,
    naming a folder with a copy of the one file, is the only way in."""
    assert "origincover" in beets.run("version").stdout
    debug = beets.run("-vv", "version").stdout
    assert f"plugin paths: ['{beets.plugindir}']" in debug
    assert beets.root != REPO and not str(beets.root).startswith(str(REPO))

    beets.configure(pluginpath=False)
    out = beets.run("version", check=False).stdout
    assert "error loading plugin origincover" in out
    assert "No module named 'beetsplug.origincover'" in out


@pytest.fixture(scope="session")
def installed(tmp_path_factory):
    """The package built and installed by uv from a copy of the repo, into
    a folder of its own. (Built from a copy: a build leaves files behind.)"""
    top = tmp_path_factory.mktemp("uv")
    (top / "src").mkdir()
    for name in ("beetsplug", "pyproject.toml", "README.md"):
        source = REPO / name
        if source.is_dir():
            shutil.copytree(source, top / "src" / name)
        elif source.exists():
            shutil.copy(source, top / "src" / name)
    subprocess.run(
        ["uv", "pip", "install", "--quiet", "--offline", "--no-deps",
         "--python", shutil.which("beets-python"),
         "--target", str(top / "site"), str(top / "src")],
        check=True,
    )
    return top / "site"


def test_loads_when_installed_with_uv(beets, installed, pics):
    """uv puts `origincover.py` in a `beetsplug` folder on Python's path,
    where it joins the plugins beets comes with. No `pluginpath`."""
    assert (installed / "beetsplug" / "origincover.py").is_file()
    assert not (installed / "beetsplug" / "__init__.py").exists()
    beets.env = {"PYTHONPATH": str(installed)}
    # originfile is not part of this package: only origincover goes by uv.
    beets.configure(
        plugins=[p for p in beets.plugins if p != "originfile"],
        pluginpath=False,
    )
    assert "origincover" in beets.run("version").stdout
    beets.import_(str(beets.album(files={"cover.jpg": pics.red})))
    assert_cover(beets, beets.album_dir(), pics.red, origin=False)


# An import of one folder.


def test_import_gives_the_album_its_cover(beets, pics):
    source = beets.album(files={"cover.jpg": pics.red})
    out = do_import(beets, source).stdout
    assert said(beets, out) == []  # Quiet import, quiet plugin.
    assert_cover(beets, beets.album_dir(), pics.red)


def test_the_debug_line_says_from_where_to_where(beets, pics):
    source = beets.album(files={"cover.jpg": pics.red})
    out = beets.run("-vv", "import", "-A", "-q", str(source),
                    warns=True).stdout
    dest = beets.album_dir() / "cover.jpg"
    assert plugin_lines(out) == [
        f"origincover: {source / 'cover.jpg'} -> {dest}"
    ]


@pytest.mark.parametrize("move", [False, True], ids=["copy", "import.move"])
def test_read_only_source_is_left_alone(beets, pics, move):
    """Read-only files, in a read-only folder when beets only copies. With
    `import.move` beets itself takes the audio out of the source folder; the
    picture must still be copied, not moved."""
    source = beets.album(files={"cover.jpg": pics.red})
    stamp(source / "cover.jpg")
    stamp(source / ORIGIN)
    if move:
        beets.configure(import_extra="  move: yes")
    if move:
        # (The audio stays writable: it moves, and scrub must scrub it.)
        for name in ("cover.jpg", ORIGIN):
            (source / name).chmod(0o440)
    else:
        for path in source.iterdir():
            path.chmod(0o440)
        source.chmod(0o550)
    before = snapshot(source)
    try:
        result = beets.import_(str(source))
        after = snapshot(source)
    finally:
        source.chmod(0o755)
    assert said(beets, result.stdout) == []

    if move:
        for name in ("cover.jpg", ORIGIN):
            assert after[name] == before[name]
        assert sorted(after) == [".", "cover.jpg", ORIGIN]
    else:
        assert after == before
    assert_cover(beets, beets.album_dir(), pics.red)


def test_import_move_leaves_the_picture_in_the_source(beets, pics):
    source = beets.album(files={"cover.jpg": pics.red})
    stamp(source / "cover.jpg")
    beets.configure(import_extra="  move: yes")
    beets.import_(str(source))
    assert (source / "cover.jpg").read_bytes() == pics.red
    assert (source / "cover.jpg").stat().st_mtime == OLD
    assert_cover(beets, beets.album_dir(), pics.red)


def test_15_megabyte_jpeg_arrives_byte_for_byte(beets, pics):
    big = pics.red + os.urandom(15_000_000 - len(pics.red))
    assert len(big) == 15_000_000 and big.startswith(b"\xff\xd8\xff")
    source = beets.album(files={"cover.jpg": big})
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), big)


# Which picture counts: the names, one rule each.

R, G, B = "red", "green", "blue"
WINS = {
    # The case fetchart gets wrong.
    "cover.jpg beats Back Cover.jpg":
        {"cover.jpg": R, "The Album Back Cover.jpg": B},
    "cover.jpg beats folder.jpg and front.jpg":
        {"cover.jpg": R, "folder.jpg": B, "front.jpg": G},
    "Cover.JPG, in any case": {"Cover.JPG": R, "Another.jpg": B},
    "cover.jpg beats cover.jpeg": {"cover.jpg": R, "cover.jpeg": B},
    "cover.jpeg": {"cover.jpeg": R, "Another.jpg": B},
    "folder.jpg beats front.jpg": {"folder.jpg": R, "front.jpg": B},
    "folder.jpeg": {"folder.jpeg": R, "front.jpg": B},
    "front.jpg beats back.jpg": {"front.jpg": R, "back.jpg": B},
    "front.jpeg beats back.jpg": {"front.jpeg": R, "back.jpg": B},
    "a single JPEG of any name": {"The Album.jpg": R},
    "a single JPEG ending .JPEG": {"Whatever.JPEG": R},
}


@pytest.mark.parametrize("files", WINS.values(), ids=WINS.keys())
def test_the_picture_that_counts(beets, pics, files):
    """The red one is the one that must become the cover."""
    colours = {R: pics.red, G: pics.green, B: pics.blue}
    source = beets.album(files={n: colours[c] for n, c in files.items()})
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), pics.red)


@pytest.mark.parametrize("name", ["cover.png", "COVER.PNG"])
def test_png_alone_gives_no_cover(beets, pics, name):
    source = beets.album(files={name: pics.png})
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source, found=name)]
    assert_no_cover(beets, beets.album_dir())


def test_png_next_to_cover_jpg_gives_the_jpeg(beets, pics):
    source = beets.album(files={"cover.png": pics.png, "cover.jpg": pics.red})
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), pics.red)


def test_png_next_to_one_jpeg_of_any_name_gives_the_jpeg(beets, pics):
    """The PNG does not count for the rule of the single JPEG."""
    source = beets.album(files={"cover.png": pics.png, "Scan.jpg": pics.red})
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), pics.red)


def test_two_jpegs_with_no_name_that_counts_give_none(beets, pics):
    source = beets.album(files={"A.jpg": pics.red, "B.jpg": pics.blue})
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source, found="A.jpg, B.jpg")]
    assert_no_cover(beets, beets.album_dir())


def test_a_picture_only_in_a_subfolder_gives_none(beets, pics):
    source = beets.album(files={"Artwork/cover.jpg": pics.red})
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source)]
    assert_no_cover(beets, beets.album_dir())


def test_a_link_is_not_followed(beets, pics):
    real = beets.put(beets.root / "elsewhere", "real.jpg", pics.red)
    source = beets.album()
    (source / "cover.jpg").symlink_to(real)
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source)]
    assert_no_cover(beets, beets.album_dir())


def test_a_link_does_not_count_among_the_jpegs(beets, pics):
    """The link is as if absent: `front.jpg` is the single JPEG."""
    real = beets.put(beets.root / "elsewhere", "real.jpg", pics.red)
    source = beets.album(files={"front.jpg": pics.blue})
    (source / "cover.jpg").symlink_to(real)
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), pics.blue)


def test_a_folder_named_cover_jpg_is_not_a_picture(beets, pics):
    source = beets.album()
    (source / "cover.jpg").mkdir()
    beets.put(source / "cover.jpg", "inside.jpg", pics.red)
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source)]
    assert_no_cover(beets, beets.album_dir())


def test_a_folder_named_cover_jpg_does_not_count_among_the_jpegs(beets, pics):
    source = beets.album(files={"Scan.jpg": pics.blue})
    (source / "cover.jpg").mkdir()
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), pics.blue)


# No picture.


def test_no_picture_is_one_line_and_nothing_else(beets):
    source = beets.album()
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source)]
    assert_no_cover(beets, beets.album_dir())


# A file that is not the picture it is named.


@pytest.mark.parametrize(
    "what", ["png", "text"], ids=["a PNG named cover.jpg", "a text file"]
)
def test_not_a_jpeg_is_a_warning_and_no_cover(beets, pics, what):
    data = pics.png if what == "png" else b"not a picture at all\n"
    source = beets.album(files={"cover.jpg": data})
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [
        f"origincover: could not use {source / 'cover.jpg'} as the cover: "
        "it is not a JPEG"
    ]
    assert_no_cover(beets, beets.album_dir())


def test_unreadable_picture_names_the_step_and_the_file(beets, pics):
    source = beets.album(files={"cover.jpg": pics.red})
    (source / "cover.jpg").chmod(0o000)
    try:
        out = do_import(beets, source, warns=True).stdout
    finally:
        (source / "cover.jpg").chmod(0o644)
    assert said(beets, out) == plugin_lines(out)
    assert len(plugin_lines(out)) == 1
    assert plugin_lines(out)[0].startswith(
        f"origincover: could not read {source / 'cover.jpg'}: ")
    assert "Permission denied" in out
    assert_no_cover(beets, beets.album_dir())


@pytest.fixture
def chmod_fails(tmp_path):
    """An environment for `beet` in which the mode of a cover cannot be
    changed, as when the file belongs to another user."""
    site = tmp_path / "chmod_fails"
    site.mkdir()
    (site / "sitecustomize.py").write_text(
        "import os\n"
        "_chmod = os.chmod\n"
        "def chmod(path, mode, **kwargs):\n"
        "    if os.path.basename(os.fsdecode(path)) == 'cover.jpg':\n"
        "        raise PermissionError(1, 'Operation not permitted', path)\n"
        "    return _chmod(path, mode, **kwargs)\n"
        "os.chmod = chmod\n"
    )
    return {"PYTHONPATH": str(site)}


def test_failure_after_the_copy_leaves_no_cover_and_no_file(
    beets, pics, chmod_fails
):
    """The picture is copied and set, then the mode cannot be changed: the
    album ends without a cover and its folder without the file."""
    source = beets.album(files={"cover.jpg": pics.red})
    dest = beets.album_dir() / "cover.jpg"
    out = do_import(beets, source, warns=True, env=chmod_fails).stdout
    assert (
        f"origincover: could not set {dest} as the cover "
        f"(copied from {source / 'cover.jpg'}): "
    ) in out
    assert "Operation not permitted" in out
    assert len(plugin_lines(out)) == 1
    assert_no_cover(beets, beets.album_dir())


def test_foreign_cover_jpg_in_the_album_folder_is_left_alone(beets, pics):
    folder = beets.album_dir()
    folder.mkdir(parents=True)
    there = stamp(beets.put(folder, "cover.jpg", pics.blue))
    source = beets.album(files={"cover.jpg": pics.red})
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [
        f"origincover: could not set {folder / 'cover.jpg'} as the cover "
        f"from {source / 'cover.jpg'}: a file of that name is already there "
        "and is not this album's"
    ]
    assert there.read_bytes() == pics.blue
    assert there.stat().st_mtime == OLD
    assert beets.artpaths("album:The Album") == [""]
    assert beets.tree(folder) == sorted(
        [*AUDIO, "cover.jpg", *([ORIGIN] if beets.carries_origin else [])]
    )


# Multi-disc.


@pytest.mark.parametrize("origin", [True, False],
                         ids=["with origin file", "cover only"])
def test_multi_disc_cover_at_the_top(beets, pics, origin):
    top = beets.discs(beets.root / "incoming" / "Double")
    beets.put(top, "cover.jpg", pics.red)
    if origin:
        (top / ORIGIN).write_text(ORIGIN_TEXT)
    out = do_import(beets, top).stdout
    assert said(beets, out) == []
    assert beets.run("ls", "-a").stdout.count("\n") == 1
    assert_cover(beets, beets.album_dir(album="1999 - Double"), pics.red,
                 DOUBLE, origin, album="Double")


@pytest.mark.parametrize("origin", [True, False],
                         ids=["top has a file", "top has no file"])
def test_multi_disc_picture_in_the_first_disc_folder_only(
    beets, pics, origin
):
    """Not the plugin's concern: no cover. When the top holds no file at all
    beets takes the top as the root of the album, and the paths differ."""
    top = beets.discs(beets.root / "incoming" / "Double")
    beets.put(top / "CD 1", "cover.jpg", pics.red)
    if origin:
        (top / ORIGIN).write_text(ORIGIN_TEXT)
    out = do_import(beets, top, warns=True).stdout
    assert said(beets, out) == [no_cover_line(top, album="The Artist - Double")]
    assert_no_cover(beets, beets.album_dir(album="1999 - Double"),
                    DOUBLE, origin, album="Double")


def test_disc_folders_next_to_another_album_and_a_stray_picture(beets, pics):
    """Two disc folders directly in the folder given to `beet import`: the
    folder they have in common is not their album's, and the stray picture
    in it is nobody's. The other album gets its own cover."""
    incoming = beets.root / "incoming"
    beets.discs(incoming)
    beets.put(incoming, "picture.jpg", pics.green)
    beets.album(name="Other Album", files={"cover.jpg": pics.blue})
    out = do_import(beets, incoming, warns=True).stdout

    assert said(beets, out) == [
        f"origincover: no cover for The Artist - Double: {incoming} holds "
        "other music next to its disc folders, so no picture was taken "
        "from it"
    ]
    assert beets.run("ls", "-a").stdout.count("\n") == 2
    assert_no_cover(beets, beets.album_dir(album="1999 - Double"),
                    DOUBLE, origin=False, album="Double")
    assert_cover(beets, beets.album_dir(album="1999 - Other Album"),
                 pics.blue, album="Other Album")


def non_audio(folder):
    """What an import with `import.move` must leave in the source: every
    file that is not music, with its bytes, mode and modification time."""
    out = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix != ".flac":
            st = path.lstat()
            out[str(path.relative_to(folder))] = (
                oct(st.st_mode), st.st_mtime_ns, path.read_bytes()
            )
    return out


def doubt_line(incoming):
    return (
        f"origincover: no cover for The Artist - Double: {incoming} holds "
        "other music next to its disc folders, so no picture was taken "
        "from it"
    )


@pytest.mark.parametrize("move", [False, True], ids=["copy", "import.move"])
@pytest.mark.parametrize("other", ["A Other", "Z Other"],
                         ids=["other-first", "other-last"])
def test_disc_folders_next_to_an_album_that_sorts_before_or_after(
    beets, pics, move, other
):
    """Whichever album beets imports first, and even when `import.move` has
    already taken the other album's audio out of the folder, the disc folders
    are not given the stray picture."""
    incoming = beets.root / "incoming"
    beets.discs(incoming)
    beets.put(incoming, "picture.jpg", pics.green)
    beets.album(name="Other Album", folder=other,
                files={"cover.jpg": pics.blue})
    if move:
        beets.configure(import_extra="  move: yes")
        before = non_audio(incoming)
        out = beets.import_(str(incoming), warns=True).stdout
        # The audio has left; everything else is as it was.
        assert non_audio(incoming) == before
        assert not list(incoming.rglob("*.flac"))
        assert not [p for p in beets.tree() if ".origincover" in p]
    else:
        out = do_import(beets, incoming, warns=True).stdout

    assert said(beets, out) == [doubt_line(incoming)]
    assert beets.run("ls", "-a").stdout.count("\n") == 2
    assert_no_cover(beets, beets.album_dir(album="1999 - Double"),
                    DOUBLE, origin=False, album="Double")
    assert_cover(beets, beets.album_dir(album="1999 - Other Album"),
                 pics.blue, album="Other Album")


@pytest.mark.parametrize("move", [False, True], ids=["copy", "import.move"])
def test_disc_folders_next_to_a_linked_album_and_a_stray_picture(
    beets, pics, move
):
    """beets follows the link `Zed` and imports what it leads to: the folder
    holds other music, though not in a real subfolder."""
    incoming = beets.root / "incoming"
    beets.discs(incoming)
    beets.put(incoming, "picture.jpg", pics.green)
    zed = beets.album(name="Zed Album", folder="../elsewhere/Zed",
                      files={"cover.jpg": pics.blue})
    (incoming / "Zed").symlink_to(zed.resolve())
    if move:
        beets.configure(import_extra="  move: yes")
    out = beets.import_(str(incoming), warns=True).stdout

    assert said(beets, out) == [doubt_line(incoming)]
    assert beets.artpaths("album:Double") == [""]
    assert (incoming / "picture.jpg").read_bytes() == pics.green
    assert beets.tree(beets.album_dir(album="1999 - Double")) == expected(
        beets, DOUBLE, False, False)


def test_disc_folders_next_to_a_loose_track_and_a_stray_picture(beets, pics):
    """The other music is a track lying in the folder itself."""
    incoming = beets.root / "incoming"
    beets.discs(incoming)
    beets.put(incoming, "picture.jpg", pics.green)
    beets.track(incoming / "loose.flac", artist="Someone", album="Loose",
                title="Loose", track=1, year=1999)
    out = do_import(beets, incoming, warns=True).stdout
    assert f"{incoming} holds other music" in out
    assert len(plugin_lines(out)) == 1
    assert beets.artpaths("album:Double") == [""]
    # (The loose track is an album of its own, whose folder does hold the
    # picture; that is not in question here.)


# Re-import, and what else beets does to an album already in the library.

NOTHING_TO_DO = {
    "reimport-path": ["import", "-A", "-q", "{folder}"],
    "reimport-query": ["import", "-A", "-q", "-L", "album:The Album"],
    "modify": ["modify", "-y", "-a", "album:The Album", "label=Some Label"],
    "move": ["move", "-a", "album:The Album"],
}


@pytest.mark.parametrize("command", NOTHING_TO_DO.values(),
                         ids=NOTHING_TO_DO.keys())
def test_album_that_stays_in_its_folder_keeps_its_cover(
    beets, pics, album, command
):
    """Re-import, `modify`, `move`: nothing to do for the plugin. A stray
    picture that could be taken is there to show it does not look."""
    beets.put(beets.root / "incoming", "cover.jpg", pics.blue)
    inode = (album / "cover.jpg").stat().st_ino
    args = [arg.format(folder=album) for arg in command]
    out = beets.run("-vv", *args).stdout
    assert "origincover:" not in out
    assert (album / "cover.jpg").stat().st_ino == inode
    assert_cover(beets, album, pics.red)


@pytest.mark.parametrize("how", ["path", "query"])
def test_reimport_that_renames_the_folder_moves_the_cover(
    beets, pics, album, how
):
    which = [str(album)] if how == "path" else ["-L", "album:The Album"]
    beets.import_("--set", "album=Renamed", *which)
    new = beets.album_dir(album="1999 - Renamed")
    assert not album.exists()
    assert_cover(beets, new, pics.red, album="Renamed")


@pytest.mark.parametrize("by", ["album", "items"])
def test_move_carries_the_cover(beets, pics, album, by):
    beets.run("modify", "-y", "-a", "-M", "album:The Album", "album=Renamed")
    assert (album / "cover.jpg").exists()  # -M: nothing has moved yet.
    beets.run("move", *(["-a"] if by == "album" else []), "album:Renamed")
    assert not album.exists()
    assert_cover(beets, beets.album_dir(album="1999 - Renamed"), pics.red,
                 album="Renamed")


def test_modify_that_renames_the_album_folder_carries_the_cover(
    beets, pics, album
):
    beets.run("modify", "-y", "-a", "album:The Album", "album=Renamed")
    assert not album.exists()
    assert_cover(beets, beets.album_dir(album="1999 - Renamed"), pics.red,
                 album="Renamed")


def test_remove_with_delete_takes_the_cover(beets, album):
    beets.run("remove", "-a", "-d", "-f", "album:The Album")
    assert beets.tree() == []
    assert beets.run("ls", "-a").stdout == ""


def test_remove_without_delete_leaves_the_cover(beets, pics, album):
    beets.run("remove", "-a", "-f", "album:The Album")
    assert beets.run("ls", "-a").stdout == ""
    assert (album / "cover.jpg").read_bytes() == pics.red


# An import that replaces a duplicate.


@pytest.mark.parametrize("how", ["config", "prompt"])
def test_import_replacing_a_duplicate_in_the_same_folder(beets, pics, how):
    """The old album, cover and all, goes before the new one is copied: the
    new cover meets nothing in its way."""
    do_import(beets, beets.album(files={"cover.jpg": pics.red}))
    folder = beets.album_dir()
    second = beets.album(folder="second", files={"cover.jpg": pics.blue})
    if how == "config":
        beets.configure(import_extra="  duplicate_action: remove")
        do_import(beets, second)
    else:
        out = do_import(beets, second, quiet=False, input="r\n").stdout
        assert "already in the library" in out
    assert beets.run("ls", "-a").stdout.count("\n") == 1
    assert_cover(beets, folder, pics.blue)


def test_import_replacing_a_duplicate_without_a_cover(beets, pics):
    """The new download has no picture: the old cover must not stay."""
    do_import(beets, beets.album(files={"cover.jpg": pics.red}))
    second = beets.album(folder="second")
    beets.configure(import_extra="  duplicate_action: remove")
    out = do_import(beets, second, warns=True).stdout
    assert said(beets, out) == [no_cover_line(second)]
    assert_no_cover(beets, beets.album_dir())


# A cover that is already there.


def test_album_that_has_a_cover_keeps_it(beets, pics):
    """With `fetchart` first and at `auto: yes`, it sets the cover from the
    folder before the plugin gets to the album. Its names (cover, front, art,
    album, folder) differ from ours (cover, folder, front): `folder.jpg` next
    to `front.jpg` is `front.jpg` for fetchart and `folder.jpg` for us."""
    plugins = list(beets.plugins)
    if "fetchart" not in plugins:
        plugins.insert(0, "fetchart")
    assert plugins.index("fetchart") < plugins.index("origincover")
    beets.configure(plugins=plugins, fetchart_auto=True)
    source = beets.album(files={"folder.jpg": pics.red, "front.jpg": pics.blue})
    do_import(beets, source)
    assert_cover(beets, beets.album_dir(), pics.blue)


# Albums that were not imported as a folder.

AS_FILES = ("origincover: no cover for {}: it was imported as files and not "
            "as a folder, so no picture was taken")


def test_grouped_albums_get_no_cover(beets, pics):
    """`-g`: two albums' tracks in one folder with a cover.jpg that could
    belong to either."""
    top = beets.root / "incoming" / "Mixed"
    for album, artist in [("First", "One"), ("Second", "Two")]:
        for n in (1, 2):
            beets.track(top / f"{album} {n}.flac", artist=artist,
                        albumartist=artist, album=album, title=f"T{n}",
                        track=n, tracktotal=2, year=1999)
    beets.put(top, "cover.jpg", pics.red)
    out = do_import(beets, top, "-g", warns=True).stdout
    assert sorted(plugin_lines(out)) == [
        AS_FILES.format("One - First"), AS_FILES.format("Two - Second"),
    ]
    assert beets.artpaths() == ["", ""]
    assert not list(beets.library.rglob("*.jpg"))


def test_one_file_given_to_import_gets_no_cover(beets, pics):
    source = beets.album(files={"cover.jpg": pics.red})
    track = source / AUDIO[0]
    before = snapshot(source)
    out = beets.import_(str(track), warns=True).stdout
    assert snapshot(source) == before
    assert plugin_lines(out) == [AS_FILES.format(ARTIST_ALBUM)]
    assert beets.artpaths() == [""]
    assert not list(beets.library.rglob("*.jpg"))


# A re-import of an album without a cover.


@pytest.mark.parametrize("how", ["path", "query"])
@pytest.mark.parametrize("verbose", [[], ["-vv"]], ids=["quiet", "vv"])
def test_reimport_of_an_album_without_a_cover_takes_no_picture(
    beets, pics, how, verbose
):
    """The plugin leaves a re-import alone, whatever lies in the album's
    library folder: a picture put there by hand is not taken."""
    source = beets.album()
    out = do_import(beets, source, warns=True).stdout
    assert said(beets, out) == [no_cover_line(source)]
    folder = beets.album_dir()
    scan = stamp(beets.put(folder, "scan.jpg", pics.green))
    # (Not the audio: `scrub` rewrites it on any re-import.)
    before = non_audio(folder)
    which = [str(folder)] if how == "path" else ["-L", "album:The Album"]
    out = beets.run(*verbose, "import", "-A", "-q", *which).stdout
    assert plugin_lines(out) == []
    assert beets.artpaths("album:The Album") == [""]
    assert scan.read_bytes() == pics.green
    assert not (folder / "cover.jpg").exists()
    assert non_audio(folder) == before


# Compilations and singletons.


def test_compilation_gets_its_cover(beets, pics):
    top = beets.root / "incoming" / "Comp"
    for n, artist in enumerate(["One", "Two", "Three"], start=1):
        beets.track(
            top / f"{n:02}.flac", artist=artist, album="The Comp",
            title=f"Track {n}", track=n, tracktotal=3, year=1999, comp=True,
        )
    beets.put(top, "cover.jpg", pics.red)
    (top / ORIGIN).write_text(ORIGIN_TEXT)
    out = do_import(beets, top).stdout
    assert said(beets, out) == []
    assert_cover(beets, beets.library / "Compilations" / "The Comp",
                 pics.red, ["01 Track 1.flac", "02 Track 2.flac",
                            "03 Track 3.flac"], album="The Comp")


def test_singleton_gets_nothing_and_the_plugin_says_nothing(beets, pics):
    source = beets.album(files={"cover.jpg": pics.red})
    out = do_import(beets, source, "-s").stdout
    assert said(beets, out) == []
    assert beets.tree() == [
        "Non-Album/", "Non-Album/The Artist/",
        "Non-Album/The Artist/Track 1.flac",
        "Non-Album/The Artist/Track 2.flac",
    ]
    assert beets.run("ls", "-a").stdout == ""


# The real configuration, and its sibling plugin.


def test_real_configuration_brings_the_cover_and_the_origin_file(
    make_beets, pics
):
    """An import the way it really runs, short of MusicBrainz: `originquery`
    reads the origin file from the source folder, no release is found, the
    album is taken as-is, `permissions` sets the modes, and `originfile` and
    `origincover` each bring their file."""
    if not ORIGINFILE.exists():
        pytest.skip("no checkout of originfile at /originfile")
    beets = make_beets("real", REAL)
    source = beets.album(files={"cover.jpg": pics.red})
    for path in source.iterdir():
        path.chmod(0o440)
    before = snapshot(source)

    out = beets.run("import", str(source), input="u\n").stdout
    assert "Using origin file" in out and "CAT 001" in out  # originquery
    assert "origincover:" not in out

    assert snapshot(source) == before
    folder = beets.album_dir()
    assert beets.tree(folder) == [*AUDIO, "cover.jpg", ORIGIN]
    assert (folder / ORIGIN).read_text() == ORIGIN_TEXT
    assert_cover(beets, folder, pics.red)
    assert {mode(p) for p in folder.iterdir()} == {0o644}
    assert mode(folder) == mode(folder.parent) == 0o2755

    # Re-import by query: audio, cover and origin file all move.
    beets.run("import", "-L", "--set", "album=Renamed", "album:The Album",
              input="u\n")
    new = beets.album_dir(album="1999 - Renamed")
    assert beets.tree() == [
        "The Artist/", "The Artist/1999 - Renamed/",
        "The Artist/1999 - Renamed/01 Track 1.flac",
        "The Artist/1999 - Renamed/02 Track 2.flac",
        "The Artist/1999 - Renamed/cover.jpg",
        f"The Artist/1999 - Renamed/{ORIGIN}",
    ]
    assert_cover(beets, new, pics.red, album="Renamed")

    beets.run("remove", "-a", "-d", "-f", "album:Renamed")
    assert beets.tree() == []


# fetchart, going wrong. These two tests demonstrate why the plugin exists:
# what they assert about fetchart is what fetchart does today, not something
# this plugin promises.


def test_demonstration_fetchart_takes_the_back_cover(make_beets, pics):
    """`fetchart` (`auto: yes`, filesystem source) looks for the preferred
    names case-sensitively, so `The Album Back Cover.jpg` has none, sorts
    before `cover.jpg`, and passes the check that ignores case: it becomes
    the cover. The plugin takes `cover.jpg`."""
    files = {"cover.jpg": pics.red, "The Album Back Cover.jpg": pics.blue}

    old = make_beets("fetchart", ["fetchart"])
    old.configure(fetchart_auto=True)
    old.import_(str(old.album(files=files)))
    assert (old.album_dir() / "cover.jpg").read_bytes() == pics.blue

    new = make_beets("origincover", ALONE)
    do_import(new, new.album(files=files))
    assert_cover(new, new.album_dir(), pics.red)


def test_demonstration_fetchart_misses_the_cover_of_a_multi_disc_album(
    make_beets, pics
):
    """The top folder holds files, so beets makes the album of the disc
    folders alone, and `fetchart` looks in those and not above them. The
    plugin looks in the folder above."""
    def download(beets):
        top = beets.discs(beets.root / "incoming" / "Double")
        beets.put(top, "cover.jpg", pics.red)
        return top

    old = make_beets("fetchart", ["fetchart"])
    old.configure(fetchart_auto=True)
    old.import_(str(download(old)))
    folder = old.album_dir(album="1999 - Double")
    assert old.tree(folder) == DOUBLE
    assert old.artpaths("album:Double") == [""]

    new = make_beets("origincover", ALONE)
    do_import(new, download(new))
    assert_cover(new, new.album_dir(album="1999 - Double"), pics.red,
                 DOUBLE, album="Double")

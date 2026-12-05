"""Give an album its cover at import, from the picture that came with it.

When an album is imported from outside the library, this plugin looks for
a picture in one folder of the download: the album's top folder, which is
the folder the audio is in or, when the discs are in subfolders, the folder
above them. Disc folders and other subfolders are never looked in.

The picture it takes is the first of these that is there:

1. `cover.jpg` (or `cover.jpeg`),
2. `folder.jpg` (or `folder.jpeg`),
3. `front.jpg` (or `front.jpeg`),
4. the only JPEG in the folder, whatever it is called.

Only regular files ending in `.jpg` or `.jpeg` count; case is ignored and
links are not followed. A PNG never counts. The picture must really be a
JPEG. It is copied byte for byte and set through beets, so that it ends as
`cover.jpg` in the album's folder, recorded as the album's `artpath`, at
mode 0644. The folder imported from is only ever read.

An album that already has a cover is left alone. An album that gets none
is named in one warning line. There are no options.
"""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import threading
from contextlib import contextmanager, suppress

from beets.plugins import BeetsPlugin

__version__ = "0.1.0"

FILE_MODE = 0o644

# The names that count, best first.
PREFERRED = (
    "cover.jpg", "cover.jpeg",
    "folder.jpg", "folder.jpeg",
    "front.jpg", "front.jpeg",
)

AUDIO_EXTENSIONS = frozenset((
    ".mp3", ".flac", ".m4a", ".m4b", ".mp4", ".aac", ".alac", ".ogg", ".oga",
    ".opus", ".ape", ".wv", ".mpc", ".wma", ".asf", ".aiff", ".aif", ".aifc",
    ".dsf", ".wav",
))

JPEG_MAGIC = b"\xff\xd8\xff"


class _Failure(Exception):
    """A failure whose message is the whole warning: it names the step that
    failed and the file."""


def _reason(exc: Exception) -> str:
    """Why a step failed, without the path: the step names its files."""
    if isinstance(exc, OSError) and exc.errno is not None and exc.strerror:
        return f"[Errno {exc.errno}] {exc.strerror}"
    return str(exc) or type(exc).__name__


@contextmanager
def _step(what: str):
    """Do one step. If it fails, the failure says that it "could not"
    `what`, which names the files."""
    try:
        yield
    except _Failure:
        raise
    except Exception as exc:
        raise _Failure(f"could not {what}: {_reason(exc)}") from exc


def _inside(path: str, top: str) -> bool:
    """Whether `path` is strictly below the folder `top`."""
    return path != top and os.path.commonpath([path, top]) == top


def _name(album) -> str:
    return f"{album.albumartist} - {album.album}"


def _is_jpeg_name(name: str) -> bool:
    return name.lower().endswith((".jpg", ".jpeg"))


def _is_audio_name(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in AUDIO_EXTENSIONS


def _open_nofollow(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW)


def _pick(jpegs: list[str]) -> str | None:
    """The picture that counts among the names of the JPEGs in a folder."""
    for preferred in PREFERRED:
        found = [name for name in jpegs if name.lower() == preferred]
        if found:
            # Only a case-sensitive filesystem can have more than one.
            return preferred if preferred in found else sorted(found)[0]
    if len(jpegs) == 1:
        return jpegs[0]
    return None


def _holds_audio(folder: str) -> bool:
    """Whether there is an audio file anywhere below `folder`. Links to
    folders are followed, as beets follows them when it reads an import."""
    seen = set()
    for root, dirs, files in os.walk(folder, followlinks=True):
        real = os.path.realpath(root)
        if real in seen:
            dirs[:] = []  # A link back to where we have been.
            continue
        seen.add(real)
        if any(map(_is_audio_name, files)):
            return True
    return False


def _top_folder(
    folders: list[str], others: list[str]
) -> tuple[str | None, str | None]:
    """The top folder of the download the album was read from, as
    `(top, None)`, or `(None, why)` when it is in doubt. `others` are the
    folders that other albums of this import were read from."""
    if len(folders) == 1:
        return folders[0], None
    common = os.path.commonpath(folders)
    if common in folders:
        return common, None  # beets made it the album's root.

    # The discs sit in subfolders of `common`, which is the album's only if
    # it holds no other music: it may be the folder given to `beet import`,
    # with other albums next to these discs.
    doubt = None, (
        f"{common} holds other music next to its disc folders, "
        "so no picture was taken from it"
    )
    discs = {os.path.relpath(f, common).split(os.sep)[0] for f in folders}

    # An album imported before this one: with `import.move` its audio has
    # left the folder already, so what is on disk does not show it.
    for other in others:
        if other == common or (
            _inside(other, common)
            and os.path.relpath(other, common).split(os.sep)[0] not in discs
        ):
            return doubt
    # An album still to come, or music that beets does not import.
    with os.scandir(common) as entries:
        for entry in entries:
            if entry.name in discs:
                continue
            if entry.is_dir():
                other_music = _holds_audio(entry.path)
            else:
                other_music = _is_audio_name(entry.name)
            if other_music:
                return doubt
    return common, None


class OriginCoverPlugin(BeetsPlugin):
    def __init__(self) -> None:
        super().__init__()
        # The folders each album of this run was read from, by the folder
        # given to `beet import`. Tasks are made in one thread and their
        # files put in place in another; the lock guards this dict only.
        self._lock = threading.Lock()
        self._read_from: dict[str, list[list[str]]] = {}

        for event in ("import_task_created", "import_task_files"):
            handler = getattr(self, f"on_{event}")
            self.register_listener(event, self._guard(event, handler))

    def _guard(self, event: str, handler):
        """Wrap an event handler: a failure is a warning, never the end of
        the import."""

        def guarded(**kwargs) -> None:
            try:
                handler(**kwargs)
            except Exception as exc:
                self._warn(exc, f"handling {event}")

        return guarded

    def _warn(self, exc: Exception, doing: str) -> None:
        """Log a failure so that the line can be understood on its own. A
        step that failed has said which it was; anything else is a bug or
        trouble with the database, and gets what we were `doing`."""
        if isinstance(exc, _Failure):
            self._log.warning("{}", exc)
        else:
            self._log.warning(
                "failed while {}: {}: {}", doing, type(exc).__name__, exc
            )

    def on_import_task_created(self, task, **_) -> None:
        """beets has read an album from disk and nothing has been moved
        yet: remember where it was read from. Returns nothing, so the task
        stays as it is."""
        if getattr(task, "toppath", None) is None or not task.paths:
            return
        paths = [os.fsdecode(p) for p in task.paths]
        with self._lock:
            self._read_from.setdefault(
                os.fsdecode(task.toppath), []
            ).append(paths)

    def on_import_task_files(self, session, task, **_) -> None:
        """An import task has all its files in place. Sent once per album,
        with the album stored and `task.paths` the folders it was read
        from: one, or one per disc."""
        album = getattr(task, "album", None)
        if not getattr(task, "is_album", False) or not task.paths:
            return  # A singleton has no album to give a cover.
        if album is None:
            return
        if task.toppath is None:
            return  # Read from the library (`-L`, a merge): not ours.

        libdir = os.fsdecode(session.lib.directory)
        paths = [os.fsdecode(p) for p in task.paths]
        if any(p == libdir or _inside(p, libdir) for p in paths):
            return  # A re-import: beets carries the cover itself.
        if album.artpath:
            return  # Another plugin has given it one already.
        folders = list(dict.fromkeys(paths))
        if not all(map(os.path.isdir, folders)):
            # A file given to `beet import`, or albums grouped by their
            # tags: the folder may hold more than this album.
            self._log.warning(
                "no cover for {}: it was imported as files and not as a "
                "folder, so no picture was taken",
                _name(album),
            )
            return

        dest_dirs = {
            os.path.dirname(os.fsdecode(item.path))
            for item in task.imported_items()
        }
        dest_dirs = {d for d in dest_dirs if _inside(d, libdir)}
        if not dest_dirs:
            return  # The audio was not brought into the library.
        if len(dest_dirs) > 1:
            self._log.warning(
                "no cover for {}: its files are in several folders: {}",
                _name(album), ", ".join(sorted(dest_dirs)),
            )
            return

        with self._lock:
            others = [
                path
                for read in self._read_from.get(os.fsdecode(task.toppath), [])
                if read != paths
                for path in read
            ]
        with _step(f"look at the folders of {_name(album)}"):
            top, why = _top_folder(folders, others)
        if top is None:
            self._log.warning("no cover for {}: {}", _name(album), why)
            return

        with _step(f"look for a picture in {top}"):
            with os.scandir(top) as entries:
                files = [
                    e.name for e in entries
                    if e.is_file(follow_symlinks=False)
                ]
        picked = _pick([name for name in files if _is_jpeg_name(name)])
        if picked is None:
            pictures = sorted(
                name for name in files
                if name.lower().endswith((".jpg", ".jpeg", ".png"))
            )
            found = f" (found: {', '.join(pictures)})" if pictures else ""
            self._log.warning(
                "no cover for {}: no picture that counts in {}{}",
                _name(album), top, found,
            )
            return

        source = os.path.join(top, picked)
        dest = self._install(album, source, dest_dirs.pop())
        self._log.debug("{} -> {}", source, dest)

    def _install(self, album, source: str, dest_dir: str) -> str:
        """Copy `source` into `dest_dir` and set it as the album's cover,
        `cover.jpg`. On failure the album is left with no cover and nothing
        of ours in its folder."""
        dest = os.path.join(dest_dir, "cover.jpg")
        if os.path.lexists(dest):
            raise _Failure(
                f"could not set {dest} as the cover from {source}: a file of "
                "that name is already there and is not this album's"
            )

        tmp = None
        try:
            with _step(f"read {source}"):
                fin = open(source, "rb", opener=_open_nofollow)
            with fin:
                with _step(f"read {source}"):
                    if not stat.S_ISREG(os.fstat(fin.fileno()).st_mode):
                        raise ValueError("not a regular file")
                    magic = fin.read(len(JPEG_MAGIC))
                if magic != JPEG_MAGIC:
                    raise _Failure(
                        f"could not use {source} as the cover: "
                        "it is not a JPEG"
                    )

                # A copy of our own, next to its final place: beets then
                # only renames it, and the source is never handed to beets,
                # which could move it.
                with _step(f"copy {source} to {dest_dir}"):
                    out, tmp = tempfile.mkstemp(
                        dir=dest_dir, prefix=".origincover-", suffix=".jpg"
                    )
                    with os.fdopen(out, "wb") as fout:
                        fin.seek(0)
                        shutil.copyfileobj(fin, fout)
                        os.fchmod(fout.fileno(), FILE_MODE)

            with _step(f"set {dest} as the cover (copied from {source})"):
                album.set_art(os.fsencode(tmp), copy=False)
                if album.artpath != os.fsencode(dest):
                    raise ValueError(
                        f"beets put it at {os.fsdecode(album.artpath)}"
                    )
                # Whatever the source had, and with or without the
                # `permissions` plugin.
                os.chmod(dest, FILE_MODE)
                album.store()
        except BaseException:
            self._undo(album, tmp)
            raise
        return dest

    def _undo(self, album, tmp: str | None) -> None:
        """Take back what `_install` did, as far as it got. The album had no
        cover before, so any it has now is our copy."""
        with suppress(OSError):
            if tmp and os.path.lexists(tmp):
                os.unlink(tmp)
        if album.artpath:
            with suppress(OSError):
                os.unlink(os.fsdecode(album.artpath))
            album.artpath = None
            # A listener of `art_set` may have stored the album.
            with suppress(Exception):
                album.store()

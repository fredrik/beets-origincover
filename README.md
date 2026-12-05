# origincover

A [beets](https://beets.io) plugin that gives an album its cover at import,
from the picture that came with the download. It does at import what
`fetchart` does with its `filesystem` source, for a setup where every
download is one folder with the picture at its top.

Written for beets 2.14.1 on Python 3.13. It has no options.

## What it does

When an album is imported from outside the library, the plugin looks in one
folder of the download, takes one JPEG there, and sets it as the album's
cover through beets: it ends as `cover.jpg` in the album's folder, at mode
0644, recorded as the album's `artpath`, and beets' `art_set` event is sent.

- The folder is the album's top folder: the folder the audio is in, or, when
  the discs are in subfolders (`CD 1`, `CD 2`), the folder above them. Disc
  folders and other subfolders (`Artwork`, `Scans`) are never looked in.
- The folder above the discs is used only when it holds no other music. Two
  disc folders that sit next to other albums, in the folder given to
  `beet import`, get no cover: a picture there is not known to be theirs.
- An album imported as files and not as a folder (a file given to
  `beet import`, or albums grouped by their tags with `-g`) gets no cover:
  the folder may hold more than that album.
- The picture is copied byte for byte, whatever its size. Nothing is
  converted, resized or recompressed.
- The folder imported from is only read, also with `import.move` on.
- An album that already has a cover is left alone. So is a file named
  `cover.jpg` that is already in the album's folder and is not the album's:
  that is a warning, and nothing is overwritten.
- A re-import of an album that is in the library, `move`, `modify`, `update`
  and `remove` are beets' own business; the plugin does nothing then.
- A singleton has no album and gets no cover.

## Which picture

Only regular files ending in `.jpg` or `.jpeg` count. Names are compared
ignoring case, and links are not followed. The first of these that is there:

1. `cover.jpg`
2. `folder.jpg`
3. `front.jpg`
4. the only JPEG in the folder, whatever it is called

`.jpeg` is taken where `.jpg` is not there. A PNG is ignored as if it were
not there. The file must start as a JPEG does (`FF D8 FF`); one that does
not is a failure.

## What it says

| When | Level | Line |
|---|---|---|
| A cover was set | debug (`-vv`) | `origincover: <source> -> <album folder>/cover.jpg` |
| No picture counts | warning | `origincover: no cover for <artist> - <album>: no picture that counts in <folder> (found: A.jpg, B.jpg)` |
| The folder above the discs holds other music | warning | `origincover: no cover for <artist> - <album>: <folder> holds other music next to its disc folders, so no picture was taken from it` |
| The album was imported as files | warning | `origincover: no cover for <artist> - <album>: it was imported as files and not as a folder, so no picture was taken` |
| Something failed | warning | `origincover: could not copy <file> to <album folder>: <error>`, and likewise for the other steps |

A warning shows without `-v`. A failure never stops the import; the album is
then left without a cover and with nothing half-written in its folder.

## Installing

Enable it in the beets configuration, after `fetchart` in the list, and turn
off `fetchart` at import (it can stay loaded for `beet fetchart`):

```yaml
plugins: [..., fetchart, ..., origincover]

fetchart:
  auto: no
```

With `fetchart` still at `auto: yes` nothing breaks: `fetchart` sets its
cover first and `origincover` leaves it.

**As a single file.** Put `beetsplug/origincover.py` in a folder of its own,
say next to the configuration, and name that folder:

```yaml
pluginpath: [/config/plugins]    # holds origincover.py
```

It needs nothing but beets and the standard library. Give the path in full:
a relative one is taken from the directory beets is started in.

**As a package.** `uv tool install beets --with /path/to/this/repo`, next to
whatever else beets is installed `--with` (or `uv pip install` into the
environment beets is in). No `pluginpath` then; building it needs
setuptools, which uv fetches.

## Tests

The tests drive the real beets in a container that has what the real
installation has (see `Containerfile`); beets is not needed on the host.

```sh
./dev build          # once
./dev test           # pytest; arguments are passed on
```

Each test makes its library and its folders to import under the container's
`/tmp` and loads the plugin as a single file through `pluginpath`; one test
installs it with uv instead. Most run twice: with `origincover` alone, and
among the other plugins of the real configuration. If a checkout of
[originfile](https://github.com/fredrik/beets-originfile) is next to this
repo, `./dev` shows it to the container and the second run loads it too.

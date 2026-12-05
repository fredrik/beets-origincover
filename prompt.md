Write a small beets plugin called `origincover` that gives an album its cover
at import, from the picture that came with the download. It takes over, at
import, the job that beets' own `fetchart` plugin does today with its
`filesystem` source. This prompt is everything you need to know about my
setup.

It is the second plugin of its kind. The first, `originfile`, carries each
album's `origin.yaml` along with the album; it is in `~/code/originfile` and
at `github.com/fredrik/beets-originfile`. If that checkout is there, read it
before you start: its layout, its `Containerfile` and `dev`, its tests and
its README are the model for this one, and it has already answered some of
the questions below for the same beets. This prompt does not depend on it:
what you need from it is also said here.

## Where to work

- This directory, `~/code/origincover`, is the project: a git repo that will
  hold the plugin and nothing else. Everything you write goes here. It starts
  with this prompt and one empty commit.
- My beets runs on another machine. You do not need it and must not reach for
  it: do not ssh anywhere, and do not look for my beets config or library.
  Putting the plugin into use there is mine to do afterwards.
- beets is not installed on this machine, and is not to be. Do not install it
  on the host and do not create a virtualenv. It runs in a development
  container that you set up first, with podman, driven by a script `dev`:

  | Command | Does |
  |---|---|
  | `./dev build` | builds the image; the only step that needs the network |
  | `./dev test [args]` | pytest in the container, arguments passed on |
  | `./dev run <command>` | any command in the container, `beet` included |
  | `./dev shell` | a shell in the container |
  | `./dev source` | copies the installed beets and its plugins to `.beets-src/`, to read with your usual tools |

  Copy `Containerfile` and `dev` from `~/code/originfile` and adapt them (the
  image name, the comments, and filetote is no longer needed). If that repo
  is not there, write them to this description:
  - The image is the software of the real container: `debian:13`, with
    `python3 git ffmpeg flac imagemagick ca-certificates` from apt, and
    `beets[fetchart,lastgenre]==2.14.1` installed as a uv tool with Debian's
    Python (3.13.5), `--with
    git+https://github.com/BGarber42/beets-originquery@fd08c44bdb86a4f5fdca26e81dbf01d3e827e7dd`
    and `--with pytest`. ImageMagick is 7.1.1 there; Pillow comes with
    `beets[fetchart]`.
  - You are the user `fredrik`, UID 1000, group `users` (GID 100), as in the
    real one. `BEETSDIR` is `/tmp/beetsdir`, which does not exist until a
    test makes it.
  - Each `./dev` command gets a fresh container that is thrown away
    afterwards (`podman run --rm`), with no network (`--network none`),
    `--userns keep-id:uid=1000,gid=100`, `/tmp` as a tmpfs, and only this
    repo mounted, at `/work`.
- So every library, database and folder to import that a test uses is made
  under `/tmp` (pytest's `tmp_path` does that) and is gone afterwards. Keep
  it so: nothing a test creates belongs in the repo. Exclude `.beets-src/`
  from git through `.git/info/exclude`; do not create a `.gitignore`.
- Running `beet` in that container is fine without asking.
- If you need another package in the image, add it to the `Containerfile`,
  rebuild, and say so in your report: the real container will not have it.

## The setup the plugin will run in

- beets 2.14.1 on Python 3.13, on Debian 13: what the development container
  has. Read the beets source as installed there (`./dev source`); do not rely
  on what you remember of the beets API. It runs as `fredrik` (1000:100).
- The parts of the config that matter, as they are today:

  ```yaml
  directory: /mnt/music/beets/library
  pluginpath: /home/fredrik/.config/beets/plugins     # holds originfile.py
  plugins: [musicbrainz, scrub, zero, info, edit, fetchart, ftintitle,
            originquery, originfile, lastgenre, unimported, permissions]
  import:
    from_scratch: yes
    # the rest is default: write yes, copy yes, move no, autotag yes
  paths:
    default: $albumartist/%if{$original_year,$original_year,$year} - $album%aunique{}/$track $title
  permissions:
    file: 644
    dir: 2755
  fetchart:
    auto: yes
    sources: [filesystem]
    cautious: no
    max_filesize: 10000000
    # no cover_format: see "Why fetchart is being replaced at import"
  ```

  `art_filename` is not set, so a cover is `cover.<ext>` in the album folder,
  and beets records it as the album's `artpath`. The library is
  `<artist>/<album>/<files>`, two levels, with all discs of a multi-disc
  album in one folder, plus `Compilations/<album>/` for compilations.
- What changes when the plugin goes into use: `origincover` joins the plugin
  list and `fetchart` gets `auto: no`. `fetchart` stays loaded, because I
  still run it by hand to fetch covers online for albums that have none:
  `beet -c online-art.yaml fetchart <query>`, with a second config laid over
  the first that sets `sources: [coverart, itunes, lastfm]`,
  `cover_format: JPEG`, `minwidth: 600` and `enforce_ratio: 20%`. The plugin
  must not get in the way of that.
- In the library a cover is `cover.jpg`, a JPEG, mode 0644, in a folder at
  2755, and there is exactly one per album. There is no `cover.png`. A check
  I run fails when an album folder holds a cover that is not the album's
  `artpath`, and when `artpath` names a file that is not there. So a picture
  that is only copied into the folder is wrong: the cover has to be set
  through beets.
- An import copies, and must never change the folder it imports from. That
  folder is seeded from elsewhere afterwards; a file added, changed or
  removed there is a fault. Source files are often read-only (0440, or 0600
  in a 0700 folder).
- Most imports are unattended: a service runs `beet import -q <folder>` for
  each download and sends me beets' result. Some are by hand, with prompts.
  Either way a download is one folder: the audio in it, or in disc folders
  (`CD 1`, `CD 2`, `CD1`, `Disc 1`) below it, and `cover.jpg` and
  `origin.yaml` at its top when it has them.
- beets runs in a container that is rebuilt from an image, with the config
  put in read-only from outside. A plugin that is one file next to the config
  needs no new image; that is how `originfile` is delivered, and how this one
  will be.

## Why fetchart is being replaced at import

Three things are wrong with `fetchart`'s `filesystem` source for this job.

1. A multi-disc download comes in without its cover. beets makes the album of
   the disc folders alone when the top folder holds any file at all
   (`albums_in_dir` in `beets/importer/tasks.py`: the top counts as the root
   of the album only when it holds no file of any kind), and it always does:
   `cover.jpg` and `origin.yaml` are there. The import's log shows it
   (`Looking up: …/CD 1; …/CD 2; …/CD 3`). `fetchart` looks in exactly the
   folders of the album and not above them, so the cover at the top is never
   found.
2. It can pick the wrong picture. With `cover.jpg` and a capitalised
   `… Back Cover.jpg` in one folder it took the back cover:
   `FileSystem.filename_priority` looks for the preferred names (cover,
   front, …) case-sensitively, so `Back Cover.jpg` has none and sorts before
   `cover.jpg`, and the check that then accepts it ignores case.
3. It cannot make a JPEG of a PNG without changing the source. With
   `cover_format: JPEG` beets writes the new file next to the original, in
   the folder being imported, and deletes the original. So `cover_format` is
   off, and a PNG arrives as `cover.png`, to be put right by hand.

## What the plugin must do

- Act when an album is imported from outside the library, once per album,
  and at no other time. A re-import of an album that is already in the
  library (by path, or with `-L` and a query), `move`, `modify`, `update`
  and `remove` are not its business: beets moves and removes the recorded
  cover itself.
- Find the picture in the download. Look in the album's top folder: the one
  folder the audio is in, or, when the discs are in subfolders, the folder
  above them. Only if the top folder has no picture that counts, look in the
  folders the audio is in.
- Which picture counts. This is the part `fetchart` got wrong, so it is to be
  simple and to be tested name by name. My proposal; if you find a reason
  against it, say so in the report and do what you think is right:
  1. A file whose name without the extension is, ignoring case, exactly
     `cover`; then exactly `front`; then `folder`; then `album`; then `art`.
  2. Then a file whose name has one of those words in it as a word, ignoring
     case (`Front Cover.jpg`, `Artist - Album (cover).png`), but never one
     that also has `back`, `inlay`, `tray`, `disc`, `cd`, `booklet`,
     `spine` or `obi` as a word.
  3. Then, if the folder holds exactly one picture, that one, whatever it is
     called: a download whose only image is `Artist - Album.jpg` gets it as
     its cover today, and should still.
  4. Otherwise none.
  Among equals a JPEG goes before a PNG, and then the names in order. A
  picture is a regular file ending in `.jpg`, `.jpeg` or `.png`, ignoring
  case; do not follow links. The lists of names are config options with
  these defaults.
- Set it as the album's cover through beets, so that it ends as `cover.jpg`
  in the album's folder, is recorded as `artpath`, and the event that beets
  sends when art is set is sent. The file ends at mode 0644, whatever the
  source had and whether or not the `permissions` plugin is loaded.
- A JPEG that is within the size limit is copied as it is: the cover in the
  library is the source file byte for byte.
- A PNG, and anything else that is not a JPEG whatever its name says, is
  converted to a JPEG. Look at what the file is, not at its extension. The
  case that broke before: a 30 MB PNG, 4320×4320, 16 bits per channel with
  an alpha channel. Pillow fails on it ("cannot write mode RGBA as JPEG");
  ImageMagick made a 6.3 MB JPEG of it in seconds. The real container has
  both, and beets' own `ArtResizer` chooses between them: see what it offers
  before you call anything yourself. An alpha channel is flattened onto
  white.
- A size limit, 10 MB by default (`max_filesize`, in bytes, as `fetchart`
  has it; 0 for none): a picture over it is made smaller until it is under,
  by quality first and by dimensions if that is not enough, and never below
  600 px wide without a warning.
- All converting and shrinking happens on a copy in a temporary folder that
  is neither in the folder imported from nor in the library, and the
  temporary file is gone afterwards, also after a failure. The folder
  imported from is never written to, whatever `import.move` says: contents,
  names, modes and modification times stay exactly as they were.
- If the album already has a cover when the plugin gets to it (because
  `fetchart` still has `auto: yes`, or another plugin set one), leave it and
  say nothing.
- An album whose download has no picture that counts gets no cover. Say so
  in one line that shows without `-v`, naming the album and the folder
  looked in: I want to see it in what the unattended import sends me. When
  several pictures were there and none counted, name them in that line.
- A singleton has no album and gets no cover.
- A failure in the plugin (a picture that cannot be read, a failed
  conversion, a permission error) is logged as a warning and must not abort
  the import. Every warning names the step that failed, the file, and what
  had been done before: `could not convert <file> to JPEG: <error>`, not the
  bare error. An album whose cover failed is left without one, with nothing
  half-written in its folder.
- What it does on a normal import is one line at debug level
  (`origincover: <source> -> <album folder>/cover.jpg`, with "converted from
  PNG" or "reduced from N bytes" when that happened).

## Things to find out rather than assume

Read the installed beets 2.14.1 source for these, and say in your report what
you found.

- How a cover is set through beets (`Album.set_art` and what is around it):
  what it copies or moves, what name it gives the file, what it does when
  the album folder already has a `cover.jpg` that is not the album's, what
  event it sends, and whether the `permissions` plugin acts on that event.
- Which event or import stage to use, and what it passes. The plugin needs
  the album as it is in the library, with its files in place, and the
  folders it was read from. `originfile` uses `import_task_files` and
  `task.paths` for the same need.
- How to tell an import from outside the library from a re-import, per file,
  the way beets itself does: by whether the source is inside the library
  directory, not from the command line.
- What `task.paths` holds for a multi-disc download, and how to get from it
  to the top folder safely. The folder the disc folders have in common is
  right when the discs are `Album/CD 1` and `Album/CD 2`. It is wrong when
  two disc folders sit directly in the folder that was given to
  `beet import` next to other albums: then the common folder is not this
  album's, and a picture there belongs to no album or to another. Say how
  the plugin tells these apart, and when in doubt take no picture from
  above the audio.
- What happens to the cover when an import replaces a duplicate ("remove
  old" at the prompt) and the new album goes to the folder the old one had:
  is the old album's `cover.jpg` gone before the new one is set?
- What `fetchart` does at import when `auto: no`, and whether having both
  plugins loaded has any effect on each other; and whether `scrub`, `zero`
  or `permissions` depend on the order of plugins. Say where `origincover`
  should go in the list.
- What beets' `ArtResizer` can do in this container (which backend it picks,
  converting, resizing to a file size, reading a format and dimensions) and
  whether using it keeps the plugin to "beets and the standard library".
- How the plugin's lines reach the output. In beets 2.14.1 an event handler
  of a plugin logs at warning level by default, info with `-v` and debug with
  `-vv`; see whether that holds for the event or stage you choose, and how
  the "no cover" line can show without `-v`.
- How the plugin can be loaded. I want a single file that beets loads
  through `pluginpath`, delivered together with the config; an install as a
  package is the other way. Lay the code out so both work
  (`beetsplug/origincover.py`, beets and the standard library only, plus a
  minimal `pyproject.toml`; `beetsplug` is a namespace package and gets no
  `__init__.py`), and check with the real beets in the container that the
  `pluginpath` way loads it. A `beetsplug/` folder in the repo sits next to
  the installed `beetsplug` package when pytest runs from `/work`: see that
  the tests load the plugin the way the real config will, and not by
  accident through the working directory.

## Testing

All of it in the development container, with `./dev test`.

- Tests with pytest that drive the real beets 2.14.1, covering:
  - an import of one folder with `cover.jpg`: the album has `cover.jpg`, the
    same bytes, 0644, recorded as `artpath`;
  - the source folder left exactly as it was after every kind of import here
    (contents, names, modes and modification times; not access times), also
    with `import.move` on, and also when the picture was converted or made
    smaller;
  - a multi-disc download with the discs in subfolders and the picture at
    the top; the same with the picture in the first disc folder only; and
    two disc folders directly in the folder given to `beet import`, next to
    another album and a stray picture;
  - the names, one test per rule: `cover.jpg` next to `Back Cover.jpg` (the
    case `fetchart` gets wrong), `Cover.JPG`, `front.jpg`, `folder.jpg`,
    `cover.png` next to `cover.jpg`, `Front Cover.jpg`, a single picture
    with any name, two pictures of which neither counts, a link, and a
    folder named `cover.jpg`;
  - a PNG, and a PNG with an alpha channel and 16 bits per channel, become a
    JPEG; a JPEG named `.png` and a PNG named `.jpg` are treated as what
    they are;
  - a picture over the limit ends under it; one under it is not touched;
  - no picture: no cover, the one line, and no other output;
  - a file that is not a picture at all but is named `cover.jpg`: a warning
    that names it, the import completes, the album has no cover and its
    folder has no leftover;
  - no temporary file is left anywhere, after success and after failure;
  - an album that already has a cover when the plugin runs (with `fetchart`
    at `auto: yes` in that test) keeps it;
  - a re-import by path and one with `-L` and a query, a `beet move`, a
    `modify` that renames the album folder, and a `beet remove -d`: the
    cover is where beets puts it and the plugin has done nothing;
  - an import that replaces a duplicate in the same folder;
  - the source read-only (0440 in a 0550 folder): the cover is still 0644;
  - a compilation and a singleton.
- Imports in tests cannot reach MusicBrainz: import as-is, or stub the
  lookup. Make the small audio files and the pictures the tests need
  yourself (a second of silence; pictures made with ImageMagick or Pillow in
  the container); do not download any. The large PNG can be made, not
  stored.
- Run the cases with the plugins of the real config enabled at least once
  (`fetchart` with `auto: no`, `permissions`, `scrub`, `zero`, and
  `originquery` if it can work without a lookup), and once with
  `origincover` alone. If `~/code/originfile` is there, put its
  `beetsplug/originfile.py` on the `pluginpath` of the first run as well,
  with an `origin.yaml` in the download: the two plugins act on the same
  import and must not trip over each other.
- Show the `Back Cover.jpg` case and the multi-disc case going wrong with
  `fetchart` (`auto: yes`, `sources: [filesystem]`, without `origincover`)
  and right with `origincover`. Reproducing them first is a good way to
  learn what the importer does.

## Done means

- The repo holds the plugin, its tests, the `Containerfile` and `dev`, and a
  short `README.md` that says what the plugin does, which picture it takes,
  how to run the tests, and how to install it (the config lines to add, the
  change to `fetchart`, and what each of the two ways of loading it needs).
- The tests pass, and you have shown me the run.
- The work is committed. Subject in the imperative, with a body that says
  what changed and why. Do not push and do not create a repo on GitHub: that
  is mine to do.

## Report back with

- the event or stage you chose and why;
- what you found for each point under "Things to find out";
- the rule for which picture counts as you built it, and where it differs
  from my proposal;
- the test results;
- anything that turned out different from what this brief says;
- what I need to do to put it into use: the config change and the files to
  deliver.

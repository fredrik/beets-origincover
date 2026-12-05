# The development and test environment for origincover: the same software as
# the container beets really runs in (Debian 13, Python 3.13, beets with the same
# plugins, here installed by uv), and nothing of the real setup: no config, no
# library, no keys. Built and used through ./dev.
FROM docker.io/library/debian:13

COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /uvx /usr/local/bin/

ENV LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 git ffmpeg flac imagemagick ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# The user that owns the library in the real container: UID 1000, group users.
RUN useradd --uid 1000 --gid 100 --create-home --shell /bin/bash fredrik
USER fredrik
ENV PATH=/home/fredrik/.local/bin:$PATH
# Debian's Python and no other. The cache is in the image and /tmp is a
# tmpfs, so uv cannot hardlink from one to the other.
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy

# As in the real container; pytest is the one addition.
RUN uv tool install --python /usr/bin/python3 'beets[fetchart,lastgenre]==2.14.1' \
      --with git+https://github.com/BGarber42/beets-originquery@fd08c44bdb86a4f5fdca26e81dbf01d3e827e7dd \
      --with pytest \
 && ln -s /home/fredrik/.local/share/uv/tools/beets/bin/pytest /home/fredrik/.local/bin/pytest \
 && printf '#!/bin/sh\nexec /home/fredrik/.local/share/uv/tools/beets/bin/python "$@"\n' > /home/fredrik/.local/bin/beets-python \
 && chmod +x /home/fredrik/.local/bin/beets-python

# For the test of loading the plugin as an installed package only: the
# build backend that pyproject.toml names, put in uv's cache and not in the
# beets environment, since a test has no network to fetch it with. Nothing
# of this is in the real container, which would download it when installing.
RUN uv pip install --quiet --python /usr/bin/python3 --target /tmp/discard setuptools \
 && rm -rf /tmp/discard

# beets finds no config unless a test makes one: BEETSDIR is an empty folder
# on the container's tmpfs.
ENV BEETSDIR=/tmp/beetsdir
WORKDIR /work

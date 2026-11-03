"""Crash-safe file writing (stdlib only, no Qt)."""
from __future__ import annotations

import logging
import os
import stat
import tempfile
from pathlib import Path

log = logging.getLogger("miniide.fileio")


def atomic_write_bytes(path: os.PathLike | str, data: bytes) -> None:
    """Replace the content of ``path`` so that it is always either the complete old file or the
    complete new file - never a truncated one - even if the program or the machine dies mid-write.

    The data goes to a temporary file in the same folder, is flushed to disk, and is then swapped in
    with ``os.replace`` (an atomic rename).  Details that matter for source files:

    * a symbolic link is followed, so the link stays a link and its target is updated;
    * the permission bits (for example the executable flag of a script) are kept;
    * a read-only file stays protected: we refuse instead of silently replacing it;
    * if the swap is not possible (read-only folder, Windows refusing to replace a file that another
      program holds open) we fall back to an ordinary in-place write, which is what a plain editor does.
      A failure while writing the new content (disk full, I/O error) is *not* retried in place: the
      error is raised and the original file is left exactly as it was.

    Hard links to the file are not preserved (the new file gets a new identity).
    """
    target = Path(os.path.realpath(path))                    # follow symlinks
    mode = None
    if target.exists():
        if not os.access(target, os.W_OK):
            raise PermissionError(13, "Permission denied (file is read-only)", str(target))
        mode = stat.S_IMODE(target.stat().st_mode)

    tmp_name = None
    try:
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=".miniide-", suffix=".tmp", dir=target.parent)
        except OSError as e:                                 # cannot create files in this folder
            log.warning("cannot create a temporary file next to %s (%s); writing in place", target, e)
            tmp_name = None
        else:
            # Writing the new content is the risky part.  If it fails (disk full, I/O error) we must
            # raise and leave the original untouched - an in-place write would only make things worse.
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            try:
                if mode is not None:
                    os.chmod(tmp_name, mode)
                os.replace(tmp_name, target)
                tmp_name = None
                _fsync_directory(target.parent)
                return
            except OSError as e:                             # the swap itself was refused
                log.warning("atomic save of %s not possible (%s); writing in place", target, e)
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    with open(target, "wb") as f:                            # fallback: plain overwrite
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _fsync_directory(directory: Path) -> None:
    """Make the rename itself durable (POSIX only; best effort)."""
    if os.name != "posix":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_text(path: os.PathLike | str, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))

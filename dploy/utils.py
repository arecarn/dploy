"""
A module that contains utility function mainly used for operations in the
missing from the pathlib module.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import stat
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def get_directory_contents(directory: Path) -> list[Path]:
    """
    return a sorted list of the contents of a directory
    """
    contents: list[Path] = []

    for child in directory.iterdir():
        contents.append(child)

    return sorted(contents)


def exists_or_raise_permission_error(path: Path) -> bool:
    """
    test if a path exists, following symlinks

    Unlike Path.exists(), this raises PermissionError on every Python version.
    Path.exists() stopped doing so in Python 3.14. Any other OSError (such as a
    missing path or a symlink loop) means the path does not exist.
    """
    try:
        path.stat()
    except PermissionError:
        raise
    except OSError:
        return False
    return True


def rmtree(tree: Path) -> None:
    """
    a wrapper around shutil.rmtree to recursively delete a directory specified
    by a pathlib.Path object
    """
    shutil.rmtree(str(tree))


def is_same_file(file1: Path, file2: Path) -> bool:
    """
    test if two pathlib.Path() objects are the same file

    Compares file identity (Path.samefile) rather than resolved path strings,
    because on Windows resolve() can spell one file differently (case, 8.3
    short names). Identity needs both files to exist, so when either is
    missing, such as a dangling link, this falls back to comparing the
    resolved paths. As a side effect two hard links to one file are the same.
    """
    try:
        return file1.samefile(file2)
    except OSError:
        return file1.resolve() == file2.resolve()


def is_same_files(files1: Sequence[Path], files2: Sequence[Path]) -> bool:
    """
    test if two collection of files are equivalent, regardless of order

    Each file in files1 must pair with a distinct file in files2 (see
    is_same_file), so collections of different lengths are never equivalent.
    """
    if len(files1) != len(files2):
        return False
    unmatched = list(files2)
    for file1 in files1:
        for candidate in unmatched:
            if is_same_file(file1, candidate):
                unmatched.remove(candidate)
                break
        else:
            return False
    return True


def get_absolute_path(file: str | Path) -> Path:
    """
    get the absolute path of a pathlib.Path() object
    """
    absolute_path = os.path.abspath(os.path.expanduser(str(file)))
    return pathlib.Path(absolute_path)


def get_relative_path(path: Path, start_at: Path) -> Path:
    """
    get the relative path of a pathlib.Path() object

    TODO: consider using Path.relative_to() with walk_up=True (3.12+)
    """
    try:
        relative_path = os.path.relpath(str(path), str(start_at))
    except ValueError:  # when a relative path does not exist
        return get_absolute_path(path)

    return pathlib.Path(relative_path)


# Windows file access rights (winnt.h). Directories reuse the bits: listing is
# FILE_READ_DATA, adding a file is FILE_WRITE_DATA, traversing is FILE_EXECUTE.
# Creating a subdirectory or a directory symlink is a separate right, so a
# writable directory needs both. Removing an entry is not checked: it depends
# on DELETE on the entry, which the parent's ACL does not tell us.
_FILE_READ_DATA = 0x0001
_FILE_WRITE_DATA = 0x0002
_FILE_ADD_SUBDIRECTORY = 0x0004
_FILE_EXECUTE = 0x0020


def _has_access(path: Path, posix_mode: int, windows_rights: int) -> bool:
    """
    check the current user's access to a path, using the ACL on Windows

    `os.access` on Windows ignores ACLs, so a denied path would pass the
    collect pass and fail mid-execution, breaking the all-or-nothing promise.
    """
    if sys.platform == "win32":
        # imported here because the module needs ctypes.WinDLL at import time
        from dploy import _winaccess  # pylint: disable=import-outside-toplevel

        return _winaccess.has_access(str(path), windows_rights)
    return os.access(str(path), posix_mode)


def is_file_readable(a_file: Path) -> bool:
    """
    check if a pathlib.Path() file is readable
    """
    return _has_access(a_file, os.R_OK, _FILE_READ_DATA)


def is_file_writable(a_file: Path) -> bool:
    """
    check if a pathlib.Path() file is writable
    """
    if not _has_access(a_file, os.W_OK, _FILE_WRITE_DATA):
        return False
    # the read-only attribute is not in the ACL but blocks writes to a file
    # (not a directory); os.access reports it, so keep reporting it
    if sys.platform == "win32":
        return not os.stat(a_file).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
    return True


def is_directory_readable(directory: Path) -> bool:
    """
    check if a pathlib.Path() directory is readable
    """
    return _has_access(directory, os.R_OK, _FILE_READ_DATA)


def is_directory_writable(directory: Path) -> bool:
    """
    check if a pathlib.Path() directory is writable
    """
    return _has_access(directory, os.W_OK, _FILE_WRITE_DATA | _FILE_ADD_SUBDIRECTORY)


def is_directory_executable(directory: Path) -> bool:
    """
    check if a pathlib.Path() directory is executable
    """
    return _has_access(directory, os.X_OK, _FILE_EXECUTE)


_EXTENDED_LENGTH_PREFIX = "\\\\?\\"
_EXTENDED_LENGTH_UNC_PREFIX = "\\\\?\\UNC\\"


def strip_extended_length_prefix(target: str) -> str:
    """
    remove the Windows extended-length prefix from a path string

    os.readlink returns junction and symlink targets as \\\\?\\C:\\dir or
    \\\\?\\UNC\\server\\share. Left in, the prefix never compares equal to the
    same path written without it. A string without the prefix is returned
    unchanged.
    """
    if target.startswith(_EXTENDED_LENGTH_UNC_PREFIX):
        return "\\\\" + target[len(_EXTENDED_LENGTH_UNC_PREFIX) :]
    if target.startswith(_EXTENDED_LENGTH_PREFIX):
        return target[len(_EXTENDED_LENGTH_PREFIX) :]
    return target


def readlink(path: Path, absolute_target: bool = False) -> Path:
    """
    get the target of a symbolic link passed as a pathlib.Path object and
    provide the option to return an absolute path even if the link target is
    relative.

    Note: we can't use pathlib.Path.resolve because it doesn't work for broken
    links (it resolves the target, which may not exist). os.path.abspath is
    used instead to collapse the '..' segments a relative link produces when
    joined to its own directory: it is purely lexical, so unlike resolve() it
    works on a link whose target is gone.

    """
    link_target = os.readlink(str(path))
    # Strip before the abspath below, which would otherwise treat the prefix
    # as part of the path. POSIX filenames may legally start with a backslash.
    if os.name == "nt":
        link_target = strip_extended_length_prefix(link_target)
    if absolute_target:
        # Joining also supplies the link's drive for a rooted Windows target
        # such as \source\file, which isabs treated as absolute before 3.13.
        target = os.path.join(os.path.dirname(path), link_target)
        return pathlib.Path(os.path.abspath(target))
    return pathlib.Path(link_target)

"""
Module for the --ignore IGNORE_PATTERN flag and .dploystowignore file
"""

from __future__ import annotations

import pathlib
from typing import TYPE_CHECKING

from dploy import utils

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


NO_FOLD_MARKER = ".dploynofold"


class Ignore:
    """
    Handles ignoring of files via glob patterns either passed in directly in or
    in a specified ignore file.
    """

    def __init__(self, patterns: Sequence[str] | None, source: Path) -> None:
        input_patterns = [] if patterns is None else patterns
        self.ignored_files: list[Path] = []
        self.root = source.parent
        self._root_glob_cache: dict[str, list[Path]] = {}

        file = source.parent / pathlib.Path(".dploystowignore")

        # Excluding the marker also prevents folding a directory that contains
        # it, since folding would expose the marker in the destination.
        self.patterns = [file.name, NO_FOLD_MARKER]
        self.patterns.extend(pattern for pattern in input_patterns if pattern)
        self._read_ignore_file_patterns(file)

    def _read_ignore_file_patterns(self, file: Path) -> None:
        """
        read ignore patterns from a specified file
        """
        try:
            with open(str(file), encoding="utf-8") as afile:
                file_patterns = [line for line in afile.read().splitlines() if line]
                self.patterns.extend(file_patterns)
        except FileNotFoundError:
            pass

    def _root_glob(self, pattern: str) -> list[Path]:
        """
        self.root and self.patterns are fixed for the life of this Ignore
        instance, so each pattern's root-wide match set is computed once and
        reused. should_ignore() is called once per traversed file, and
        re-globbing the whole root on every call is the dominant cost for
        large package trees.
        """
        if pattern not in self._root_glob_cache:
            try:
                self._root_glob_cache[pattern] = list(self.root.glob(pattern))
            except (IndexError, ValueError):  # empty glob, or pattern rejected
                self._root_glob_cache[pattern] = []
        return self._root_glob_cache[pattern]

    def should_ignore(self, source: Path) -> bool:
        """
        check if a source should be ignored, based on the ignore patterns in
        self.patterns

        This checks if the ignore patterns match either the file exactly or
        its parents
        """
        for pattern in self.patterns:
            try:
                files = sorted(
                    set(source.parent.glob(pattern)) | set(self._root_glob(pattern))
                )
            except (IndexError, ValueError):  # empty glob, or pattern rejected
                continue

            for file in files:
                if utils.is_same_file(file, source) or file in source.parents:
                    return True
        return False

    def has_ignored_descendants(self, source: Path) -> bool:
        """Check whether folding a directory would expose ignored entries."""
        return any(self.should_ignore(child) for child in source.rglob("*"))

    def ignore(self, file: Path) -> None:
        """
        add a file to be ignored
        """
        self.ignored_files.append(file)

    def get_ignored_files(self) -> list[Path]:
        """
        get a list of the files that have been ignored
        """
        return self.ignored_files

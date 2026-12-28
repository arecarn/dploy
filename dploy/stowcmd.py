"""
The logic and workings behind the stow and unstow sub-commands
"""

from __future__ import annotations

import pathlib
from collections import Counter
from typing import TYPE_CHECKING

from dploy import actions, error, ignore, main, utils

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


DOTFILE_PREFIX = "dot-"


def translate_dotfile_name(name: str) -> str:
    """
    translate a 'dot-' prefixed package entry name into its dot-file
    destination name, e.g. 'dot-bashrc' becomes '.bashrc'

    A name whose prefix is followed by nothing or by a dot is left alone, as
    GNU Stow does: 'dot-' would become '.' (the destination itself) and 'dot-.'
    would become '..' (the destination's parent), either of which would place
    the link outside the directory being stowed into.
    """
    if not name.startswith(DOTFILE_PREFIX):
        return name

    remainder = name[len(DOTFILE_PREFIX) :]
    if not remainder or remainder.startswith("."):
        return name

    return "." + remainder


class AbstractBaseStow(main.AbstractBaseSubCommand):
    """
    Abstract Base class that contains the shared logic for all of the stow
    commands
    """

    def __init__(
        self,
        subcmd: str,
        packages: Sequence[str | Path],
        destination: str | Path,
        is_silent: bool,
        is_dry_run: bool,
        ignore_patterns: list[str] | None,
        skip_conflicts: bool = False,
        is_folding: bool = True,
        dotfiles: bool = False,
    ) -> None:
        self.is_unfolding = False
        self.dotfiles = dotfiles
        self.skip_conflicts = skip_conflicts
        # When False, stow never links a package directory as a whole and
        # unstow never folds a directory back into a single link (--no-folding).
        self.is_folding = is_folding
        super().__init__(
            subcmd, packages, destination, is_silent, is_dry_run, ignore_patterns
        )

    def _is_valid_input(self, packages: Sequence[Path], destination: Path) -> bool:
        """
        Check to see if the input is valid
        """
        return StowInput(self.errors, self.subcmd).is_valid(packages, destination)

    def get_directory_contents(self, directory: Path) -> list[Path]:
        """
        Get the contents of a directory while handling errors that may occur
        """
        contents: list[Path] = []

        try:
            contents = utils.get_directory_contents(directory)
        except PermissionError:
            self.errors.add(error.PermissionDenied(self.subcmd, directory))
        except FileNotFoundError:
            self.errors.add(error.NoSuchFileOrDirectory(self.subcmd, directory))
        except NotADirectoryError:
            self.errors.add(error.NoSuchDirectory(self.subcmd, directory))

        return contents

    def _are_same_file(self, package: Path, destination: Path) -> None:
        """
        Abstract method that handles the case when the package and destination
        are the same file when collecting actions
        """

    def _are_directories(self, package: Path, destination: Path) -> None:
        """
        Abstract method that handles the case when the package and destination
        are directories when collecting actions
        """

    def _are_other(self, package: Path, destination: Path) -> None:
        """
        Abstract method that handles all other cases what to do if no particular
        condition is true cases are found
        """

    def _collect_other_name_actions(  # pylint: disable=unused-argument
        self, package: Path, destination: Path
    ) -> bool:
        """
        Abstract method that collects actions for a link to package that exists
        under the name --dotfiles does not predict. destination is the name it
        does predict. Returns True if such a link was found.
        """
        return False

    def _handle_conflict(self, conflict: error.DployError) -> None:
        if self.skip_conflicts:
            self.errors.skip(conflict)
        else:
            self.errors.add(conflict)

    def _collect_actions_existing_dest(self, package: Path, destination: Path) -> None:
        """
        _collect_actions() helper to collect required actions to perform a stow
        command when the destination already exists
        """
        if utils.is_same_file(destination, package):
            if destination.is_symlink() or self.is_unfolding:
                self._are_same_file(package, destination)
            else:
                self.errors.add(
                    error.SourceIsSameAsDest(self.subcmd, destination.parent)
                )

        elif destination.is_dir() and package.is_dir():
            self._are_directories(package, destination)
        else:
            self._handle_conflict(
                error.ConflictsWithExistingFile(self.subcmd, package, destination)
            )

    def _collect_actions(self, package: Path, destination: Path) -> None:
        """
        Concrete method to collect required actions to perform a stow
        sub-command
        """

        if self.ignore.should_ignore(package):
            self.ignore.ignore(package)
            return

        if not StowInput(self.errors, self.subcmd).is_valid_collection_input(
            package, destination
        ):
            return

        package_contents = self.get_directory_contents(package)

        for entry in package_contents:
            if self.ignore.should_ignore(entry):
                self.ignore.ignore(entry)
                continue

            destination_name = entry.name
            if self.dotfiles:
                destination_name = translate_dotfile_name(destination_name)
            destination_path = destination / pathlib.Path(destination_name)
            other_name_found = self._collect_other_name_actions(entry, destination_path)

            try:
                does_destination_path_exist = utils.exists_or_raise_permission_error(
                    destination_path
                )
            except PermissionError:
                self.errors.add(error.PermissionDenied(self.subcmd, destination_path))
                return

            if does_destination_path_exist:
                self._collect_actions_existing_dest(entry, destination_path)
            elif destination_path.is_symlink():
                self._handle_conflict(
                    error.ConflictsWithExistingLink(
                        self.subcmd, entry, destination_path
                    )
                )
            elif not destination_path.parent.exists() and not self.is_unfolding:
                self.errors.add(
                    error.NoSuchDirectory(self.subcmd, destination_path.parent)
                )
            elif not other_name_found:
                self._are_other(entry, destination_path)


class Stow(AbstractBaseStow):
    """
    Concrete class implementation of the stow sub-command
    """

    def __init__(
        self,
        packages: Sequence[str | Path],
        destination: str | Path,
        is_silent: bool = True,
        is_dry_run: bool = False,
        ignore_patterns: list[str] | None = None,
        skip_conflicts: bool = False,
        is_folding: bool = True,
        dotfiles: bool = False,
    ) -> None:
        super().__init__(
            "stow",
            packages,
            destination,
            is_silent,
            is_dry_run,
            ignore_patterns,
            skip_conflicts,
            is_folding,
            dotfiles,
        )

    def _unfold(self, package: Path, destination: Path) -> None:
        """
        Method unfold a destination directory
        """
        self.is_unfolding = True
        self.actions.add(actions.UnLink(self.subcmd, destination))
        self.actions.add(actions.MakeDirectory(self.subcmd, destination))
        self._collect_actions(package, destination)
        self.is_unfolding = False

    def _handle_duplicate_actions(self) -> None:
        """
        check for symbolic link actions that would cause conflicting symbolic
        links to the same destination. Also check for actions that conflict but
        are candidates for unfolding instead.
        """
        has_conflicts = False
        dupes = self.actions.get_duplicates()

        if len(dupes) == 0:
            return

        for indices in dupes:
            first_action = self.actions.actions[indices[0]]
            remaining_actions = [self.actions.actions[i] for i in indices[1:]]

            if isinstance(first_action, actions.SymbolicLink):
                if first_action.source.is_dir():
                    self._unfold(first_action.source, first_action.path)

                    for action in remaining_actions:
                        if isinstance(action, actions.SymbolicLink):
                            self.is_unfolding = True
                            self._collect_actions(action.source, action.path)
                            self.is_unfolding = False
                else:
                    duplicate_action_sources = []
                    for i in indices:
                        action = self.actions.actions[i]
                        if isinstance(action, actions.SymbolicLink):
                            duplicate_action_sources.append(str(action.source))

                    self.errors.add(
                        error.ConflictsWithAnotherSource(
                            self.subcmd, duplicate_action_sources
                        )
                    )
                    has_conflicts = True

        if has_conflicts:
            return

        # remove duplicates
        for indices in dupes:
            for index in reversed(indices[1:]):
                del self.actions.actions[index]

        self._handle_duplicate_actions()

    def _check_for_other_actions(self) -> None:
        self._handle_duplicate_actions()

    def _are_same_file(self, package: Path, destination: Path) -> None:
        """
        what to do if package and destination are the same files
        """
        if self.is_unfolding:
            self.actions.add(actions.SymbolicLink(self.subcmd, package, destination))
        else:
            self.actions.add(actions.AlreadyLinked(self.subcmd, package, destination))

    def _are_directories(self, package: Path, destination: Path) -> None:
        if self._needs_unfolding(destination):
            self._unfold(destination.resolve(), destination)
        self._collect_actions(package, destination)

    def _needs_unfolding(self, destination: Path) -> bool:
        """
        Check whether any path component between self.destination_input and
        destination is itself a symlink, meaning destination is only reached
        by traversing into another package's folded subtree (not just
        whether destination itself is a symlink). A shared directory two or
        more levels deep is missed by a leaf-only symlink check, because
        only the top of the folded subtree is a literal symlink on disk.
        """
        current = self.destination_input
        for part in destination.relative_to(self.destination_input).parts:
            current = current / part
            if current.is_symlink():
                return True
        return False

    def _is_queued_directory(self, destination: Path) -> bool:
        """
        Check whether another package sharing `destination` has already
        queued it as a real directory (see _are_other()).
        """
        return any(
            isinstance(action, actions.MakeDirectory) and action.path == destination
            for action in self.actions.actions
        )

    def _make_directory_instead_of_link(self, package: Path, destination: Path) -> None:
        """
        Turn `destination` into a real directory instead of a symlink to
        `package`, and link the contents of `package` into it individually.
        Any sibling package's SymbolicLink action already queued for
        `destination` is replaced the same way, since it would otherwise
        collide with the MakeDirectory action added here.
        """
        sibling_sources = [
            action.source
            for action in self.actions.actions
            if isinstance(action, actions.SymbolicLink) and action.path == destination
        ]
        self.actions.actions = [
            action
            for action in self.actions.actions
            if not (
                isinstance(action, actions.SymbolicLink) and action.path == destination
            )
        ]

        if not self._is_queued_directory(destination):
            self.actions.add(actions.MakeDirectory(self.subcmd, destination))

        was_unfolding = self.is_unfolding
        self.is_unfolding = True
        try:
            for source in sibling_sources:
                self._collect_actions(source, destination)
            self._collect_actions(package, destination)
        finally:
            self.is_unfolding = was_unfolding

    def _are_other(self, package: Path, destination: Path) -> None:
        # A directory link is avoided when folding is disabled, or when some
        # of the package directory's descendants are ignored and so must be
        # left out of `destination`.
        if self._is_queued_directory(destination) or (
            package.is_dir()
            and (not self.is_folding or self.ignore.has_ignored_descendants(package))
        ):
            self._make_directory_instead_of_link(package, destination)
        else:
            self.actions.add(actions.SymbolicLink(self.subcmd, package, destination))


class UnStow(AbstractBaseStow):
    """
    Concrete class implementation of the unstow sub-command
    """

    def __init__(
        self,
        packages: Sequence[str | Path],
        destination: str | Path,
        is_silent: bool = True,
        is_dry_run: bool = False,
        ignore_patterns: list[str] | None = None,
        is_folding: bool = True,
        dotfiles: bool = False,
    ) -> None:
        # package entries whose link was already queued for removal under the
        # name the flag does not predict; set before super().__init__, which
        # collects the actions
        self._unlinked_under_other_name: set[Path] = set()
        self._no_fold_directories: set[Path] = set()
        super().__init__(
            "unstow",
            packages,
            destination,
            is_silent,
            is_dry_run,
            ignore_patterns,
            is_folding=is_folding,
            dotfiles=dotfiles,
        )

    def _are_same_file(self, package: Path, destination: Path) -> None:
        """
        what to do if package and destination are the same files
        """
        self.actions.add(actions.UnLink(self.subcmd, destination))

    def _are_directories(self, package: Path, destination: Path) -> None:
        self._collect_actions(package, destination)

    def _collect_actions(self, package: Path, destination: Path) -> None:
        super()._collect_actions(package, destination)
        self._remember_no_fold_directory(package, destination)

    def _remember_no_fold_directory(self, package: Path, destination: Path) -> None:
        marker = package / ignore.NO_FOLD_MARKER
        try:
            if marker.is_file():
                self._no_fold_directories.add(destination)
        except PermissionError:
            self.errors.add(error.PermissionDenied(self.subcmd, marker))

    def _are_other(self, package: Path, destination: Path) -> None:
        if package in self._unlinked_under_other_name:
            return
        self.actions.add(actions.AlreadyUnlinked(self.subcmd, package, destination))

    def _collect_other_name_actions(self, package: Path, destination: Path) -> bool:
        """
        Unstow matches links by what they point at, not by the name --dotfiles
        predicts: a link into package is removed whether it is named 'dot-foo'
        or '.foo'. Only links into package are touched under the other name, so
        an unrelated file there is never a conflict.
        """
        other_name = (
            package.name if self.dotfiles else translate_dotfile_name(package.name)
        )
        other_destination = destination.parent / other_name
        if other_destination == destination:
            return False
        return self._collect_links_into(package, other_destination)

    def _collect_links_into(self, package: Path, destination: Path) -> bool:
        """
        Queue an UnLink for each link under destination that points into
        package, looking in real directories (an unfolded stow) under both the
        literal and the 'dot-' translated name of each entry. Anything else is
        left alone and not reported. Returns True if any link was queued.
        """
        if destination.is_symlink():
            if not utils.is_same_file(destination, package):
                return False
            self.actions.add(actions.UnLink(self.subcmd, destination))
            self._unlinked_under_other_name.add(package)
            return True

        if not (destination.is_dir() and package.is_dir()):
            return False

        try:
            entries = utils.get_directory_contents(package)
        except OSError:
            return False

        self._remember_no_fold_directory(package, destination)
        found = False
        for entry in entries:
            if self.ignore.should_ignore(entry):
                self.ignore.ignore(entry)
                continue
            names = dict.fromkeys((entry.name, translate_dotfile_name(entry.name)))
            for name in names:
                if self._collect_links_into(entry, destination / name):
                    found = True
        return found

    def _check_for_other_actions(self) -> None:
        self._collect_folding_actions()
        self._collect_emptied_parent_actions()

    def _collect_emptied_parent_actions(self) -> None:
        """
        Remove each directory above a removed directory whose entire contents
        are also being unlinked or removed, e.g. the directories unstow leaves
        behind after a stow with --no-folding. Must run after
        _collect_folding_actions(), which queues the first removals. A
        directory that is folded back into a link is not counted as removed.
        """
        relinked = {
            a.path for a in self.actions.actions if isinstance(a, actions.SymbolicLink)
        }
        removed = [
            a.path
            for a in self.actions.actions
            if isinstance(a, actions.RemoveDirectory) and a.path not in relinked
        ]
        gone = set(removed) | set(self.actions.get_unlink_paths())

        while removed:
            parent = removed.pop().parent
            if parent in self._no_fold_directories:
                continue
            if parent in gone or utils.is_same_file(parent, self.destination_input):
                continue
            if all(item in gone for item in utils.get_directory_contents(parent)):
                self.actions.add(actions.RemoveDirectory(self.subcmd, parent))
                gone.add(parent)
                removed.append(parent)

    def _collect_folding_actions(self) -> None:
        """
        find candidates for folding i.e. when a directory contains symlinks to
        files that all share the same parent directory
        """
        for parent in self.actions.get_unlink_path_parents():
            if parent in self._no_fold_directories:
                continue
            items = utils.get_directory_contents(parent)
            other_links_parents: list[Path] = []
            other_links: list[Path] = []
            package_parent: Path | None = None
            is_normal_files_detected = False

            for item in items:
                if item not in self.actions.get_unlink_paths():
                    try:
                        does_item_exist = utils.exists_or_raise_permission_error(item)
                    except PermissionError:
                        self.errors.add(error.PermissionDenied(self.subcmd, item))
                        return

                    if does_item_exist and item.is_symlink():
                        resolved_parent = item.resolve().parent
                        package_parent = resolved_parent
                        other_links_parents.append(resolved_parent)
                        other_links.append(item)
                    else:
                        is_normal_files_detected = True
                        break

            if not is_normal_files_detected:
                other_links_parent_count = len(Counter(other_links_parents))

                if other_links_parent_count == 1:
                    if not self.is_folding:
                        continue
                    assert package_parent is not None
                    if utils.is_same_files(
                        utils.get_directory_contents(package_parent), other_links
                    ):
                        self._fold(package_parent, parent, other_links)

                elif other_links_parent_count == 0 and not utils.is_same_file(
                    parent, self.destination_input
                ):
                    self.actions.add(actions.RemoveDirectory(self.subcmd, parent))

    def _fold(self, package: Path, destination: Path, links: Sequence[Path]) -> None:
        """
        add the required actions for folding: unlink the remaining links in
        destination, which all point into package, then replace the directory
        with a single link to package. The links are unlinked as found rather
        than looked up again by package entry name, since a link made with
        --dotfiles is not named after its entry.
        """
        for link in links:
            self.actions.add(actions.UnLink(self.subcmd, link))
        self.actions.add(actions.RemoveDirectory(self.subcmd, destination))
        self.actions.add(actions.SymbolicLink(self.subcmd, package, destination))


class StowInput(main.Input):
    """
    Input validator for the stow command
    """

    def _is_valid_destination(self, destination: Path) -> bool:
        """
        Check if the destination argument is valid
        """
        result = True

        if not destination.is_dir():
            self.errors.add(error.NoSuchDirectoryToSubcmdInto(self.subcmd, destination))
            result = False
        else:
            if not utils.is_directory_writable(destination):
                self.errors.add(
                    error.InsufficientPermissionsToSubcmdTo(self.subcmd, destination)
                )
                result = False

            if not utils.is_directory_readable(destination):
                self.errors.add(
                    error.InsufficientPermissionsToSubcmdTo(self.subcmd, destination)
                )
                result = False

            if not utils.is_directory_executable(destination):
                self.errors.add(
                    error.InsufficientPermissionsToSubcmdTo(self.subcmd, destination)
                )
                result = False

        return result

    def _is_valid_package(self, package: Path) -> bool:
        """
        Check if the package argument is valid
        """
        result = True

        if not package.is_dir():
            self.errors.add(error.NoSuchDirectory(self.subcmd, package))
            result = False
        else:
            if not utils.is_directory_readable(package):
                self.errors.add(
                    error.InsufficientPermissionsToSubcmdFrom(self.subcmd, package)
                )
                result = False

            if not utils.is_directory_executable(package):
                self.errors.add(
                    error.InsufficientPermissionsToSubcmdFrom(self.subcmd, package)
                )
                result = False

        return result

    def is_valid_collection_input(self, package: Path, destination: Path) -> bool:
        """
        Helper to validate the package and destination parameters passed to
        _collect_actions()
        """
        result = True
        if not self._is_valid_package(package):
            result = False

        if destination.exists() and not self._is_valid_destination(destination):
            result = False
        return result


class Clean(main.AbstractBaseSubCommand):
    """
    Abstract Base class that contains the shared logic for all of the stow
    commands
    """

    def __init__(
        self,
        packages: Sequence[str | Path],
        destination: str | Path,
        is_silent: bool,
        is_dry_run: bool,
        ignore_patterns: list[str] | None,
    ) -> None:
        self.packages = [pathlib.Path(p) for p in packages]
        self.destination = pathlib.Path(destination)
        self.ignore_patterns = ignore_patterns
        super().__init__(
            "clean", packages, destination, is_silent, is_dry_run, ignore_patterns
        )

    def _is_valid_input(self, packages: Sequence[Path], destination: Path) -> bool:
        """
        Check to see if the input is valid
        """
        return StowInput(self.errors, self.subcmd).is_valid(packages, destination)

    def get_directory_contents(self, directory: Path) -> list[Path]:
        """
        Get the contents of a directory while handling errors that may occur
        """
        contents: list[Path] = []

        try:
            contents = utils.get_directory_contents(directory)
        except PermissionError:
            self.errors.add(error.PermissionDenied(self.subcmd, directory))
        except FileNotFoundError:
            self.errors.add(error.NoSuchFileOrDirectory(self.subcmd, directory))
        except NotADirectoryError:
            self.errors.add(error.NoSuchDirectory(self.subcmd, directory))

        return contents

    def _collect_clean_actions(
        self, packages: Sequence[Path], package_paths: set[str], destination: Path
    ) -> None:
        subdestinations = self.get_directory_contents(destination)
        for subdestination in subdestinations:
            if subdestination.is_symlink():
                link_target = utils.readlink(subdestination, absolute_target=True)
                if not link_target.exists() and not package_paths.isdisjoint(
                    set(str(p) for p in link_target.parents)
                ):
                    self.actions.add(actions.UnLink(self.subcmd, subdestination))
            elif subdestination.is_dir():
                self._collect_clean_actions(packages, package_paths, subdestination)

    def _check_for_other_actions(self) -> None:
        """
        Concrete method to collect required actions to perform a stow
        sub-command
        """
        valid_files: list[Path] = []
        for a_file in self.packages:
            self.ignore = ignore.Ignore(self.ignore_patterns, a_file)
            if self.ignore.should_ignore(a_file):
                self.ignore.ignore(a_file)
                continue

            valid_files.append(a_file)

            if not StowInput(self.errors, self.subcmd).is_valid_collection_input(
                a_file, self.destination
            ):
                return

        # NOTE: an option to make clean more aggressive is to match against a
        # package's parent rather than the package itself, this could be a good
        # --option
        package_paths = {str(utils.get_absolute_path(f)) for f in valid_files}
        self._collect_clean_actions(valid_files, package_paths, self.destination)

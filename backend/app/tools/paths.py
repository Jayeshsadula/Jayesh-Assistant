"""One path check, shared by every tool that takes a path from the model."""

from pathlib import Path, PureWindowsPath

from app.utils.exceptions import ForbiddenError


def resolve_inside(root: Path, relative_path: str) -> Path:
    """Turn a path chosen by the model into a real path, or refuse it.

    Absolute paths, drive letters and network paths are refused before the path
    is looked up, because on Windows just looking up `//server/share` contacts
    that server. `resolve()` then follows `..` and links, so neither can be used
    to leave `root`. `root` must already be resolved.
    """
    pure = PureWindowsPath(relative_path)  # understands both / and \
    if pure.drive or pure.root or "\0" in relative_path:
        raise ForbiddenError("Use a path relative to the upload folder.")

    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root):
        raise ForbiddenError("Access outside the upload folder is not allowed.")
    return candidate

from pathlib import Path


class DocumentError(Exception):
    """A repository file that cannot be read as a document."""

    def __init__(self, path: Path, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message

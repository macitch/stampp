"""Making text that came from outside safe to print."""


def printable(text: str) -> str:
    """Replace control characters, which a terminal would obey, keeping line breaks."""
    return "".join(char if char == "\n" or char.isprintable() else " " for char in text)

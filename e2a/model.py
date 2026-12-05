from dataclasses import dataclass, field


@dataclass
class BookMeta:
    title: str
    subtitle: str | None
    authors: list[str]
    publisher: str | None
    year: str | None
    description: str | None
    isbn: str | None
    language: str | None
    genres: list[str] = field(default_factory=list)


@dataclass
class TocEntry:
    title: str
    href: str            # relative to the OPF directory
    anchor: str | None
    depth: int
    parent: int | None   # index into the flat toc list


@dataclass
class Segment:
    text: str            # "" means silence only
    pause: float         # seconds of silence after the text


@dataclass
class Chapter:
    id: str              # href or href#anchor
    title: str
    read: bool
    reason: str | None
    segments: list[Segment]
    omitted: list[str]


@dataclass
class Book:
    meta: BookMeta
    chapters: list[Chapter]
    unlisted: list[tuple[str, int]]
    cover: bytes | None          # embedded / first-page cover
    notes: list[str]             # extra report lines from the reader ("Chapters: from the table of contents")


class BookError(Exception):
    """The file itself is bad (not the setup): unsupported, broken, scanned or unreadable."""

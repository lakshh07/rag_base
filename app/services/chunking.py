from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.providers.parsers import ParsedPage


@dataclass
class Chunk:
    index: int
    text: str
    page: int | None


def chunk_pages(pages: list[ParsedPage], size: int, overlap: int) -> list[Chunk]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap)
    chunks: list[Chunk] = []
    for page in pages:
        for piece in splitter.split_text(page.text):
            if piece.strip():
                chunks.append(Chunk(len(chunks), piece, page.page))

    return chunks

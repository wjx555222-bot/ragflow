from __future__ import annotations
import os
import uuid
import asyncio
import threading
import contextvars
from concurrent.futures import ThreadPoolExecutor
import json
import csv
import io
import zipfile
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer
from app.core.config import settings
from app.core.logging import get_logger
from app.models.document import Document
from app.models.document_chunk import DocumentChunk
from app.services.vector_store import add_chunks, delete_chunk_ids

logger = get_logger(__name__)

_embedding_model: SentenceTransformer | None = None
_embedding_lock = threading.Lock()
_embedding_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ragflow-embedding")


def _get_embedding_model() -> SentenceTransformer:
    global _embedding_model
    if _embedding_model is None:
        from sentence_transformers import SentenceTransformer
        logger.info("Loading embedding model: %s", settings.embedding_model)
        _embedding_model = SentenceTransformer(
            settings.embedding_model,
            device=settings.embedding_device,
        )
    return _embedding_model


def _read_text_file(file_path: str) -> str:
    with open(file_path, "rb") as source:
        content = source.read()
    encodings = ('utf-16',) if content.startswith((b'\xff\xfe', b'\xfe\xff')) else ('utf-8-sig', 'gb18030')
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeError:
            continue
    raise ValueError("Text encoding is invalid; convert the file to UTF-8 before uploading")


def _docx_text(file_path: str) -> str:
    from docx import Document as DocxDocument
    from docx.table import Table
    with zipfile.ZipFile(file_path) as archive:
        if len(archive.infolist()) > 500 or sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
            raise ValueError("Word document expands beyond the supported size")
    doc = DocxDocument(file_path)
    total_chars = 0
    row_count = 0
    def blocks(container, depth=0):
        nonlocal total_chars, row_count
        if depth > 10:
            raise ValueError("Word table nesting exceeds 10 levels")
        parts = []
        for block in container.iter_inner_content():
            if isinstance(block, Table):
                for index, row in enumerate(block.rows, 1):
                    row_count += 1
                    row_cells = row.cells
                    if row_count > 2000 or len(row_cells) > 40:
                        raise ValueError("Word tables exceed 2000 rows or 40 columns")
                    cells = [blocks(cell, depth + 1) for cell in row_cells]
                    parts.append(f"Table row {index}: " + " | ".join(cells))
            elif block.text:
                total_chars += len(block.text)
                if total_chars > 100_000:
                    raise ValueError("Word document text exceeds 100000 characters")
                parts.append(block.text)
        return "\n".join(parts)
    text = blocks(doc)
    if len(text) > 100_000:
        raise ValueError("Word document text exceeds 100000 characters")
    return text


def parse_file(file_path: str, file_type: str) -> str:
    file_type_lower = file_type.lower()
    text = ""

    if file_type_lower == "pdf":
        text = "\n".join(content for _, content in parse_pdf_pages(file_path))

    elif file_type_lower == "doc":
        raise ValueError("Legacy .doc is unsupported; convert it to .docx first")

    elif file_type_lower == "docx":
        text = _docx_text(file_path)

    elif file_type_lower in ("txt", "md"):
        text = _read_text_file(file_path)

    elif file_type_lower == "csv":
        text = "\n".join(line for _,_,line in parse_csv_rows(file_path))

    elif file_type_lower == "xlsx":
        text = "\n".join(line for _, _, line in parse_xlsx_rows(file_path))

    else:
        text = _read_text_file(file_path)

    return text.strip()


def parse_csv_rows(file_path: str) -> list[tuple[str, int, str]]:
    rows=[];size=0
    for index,values in enumerate(csv.reader(io.StringIO(_read_text_file(file_path))),1):
        if index>2000 or len(values)>40: raise ValueError('CSV exceeds 2000 records or 40 columns')
        if not any(value.strip() for value in values): continue
        line=f'CSV row {index}: '+' | '.join(values)
        size+=len(line)
        if size>100000: raise ValueError('CSV text exceeds 100000 characters')
        rows.append(('CSV',index,line))
    return rows


def parse_xlsx_rows(file_path: str) -> list[tuple[str, int, str]]:
    """Bound workbook expansion and retain exact worksheet row locations."""
    from openpyxl import load_workbook
    with zipfile.ZipFile(file_path) as archive:
        if len(archive.infolist()) > 500 or sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
            raise ValueError("Excel workbook expands beyond the supported size")
    workbook = load_workbook(file_path, read_only=True, data_only=True)
    try:
        if len(workbook.worksheets) > 10:
            raise ValueError("Excel workbook has more than 10 sheets")
        rows = []
        total_chars = 0
        for sheet in workbook.worksheets:
            for row_number, values in enumerate(sheet.iter_rows(values_only=True), start=1):
                if row_number > 2000 or len(values) > 40:
                    raise ValueError("Excel sheet exceeds 2000 rows or 40 columns")
                if not any(value is not None and str(value).strip() for value in values):
                    continue
                line = f"{sheet.title} row {row_number}: " + " | ".join(str(value).strip() if value is not None else "" for value in values)
                total_chars += len(line)
                if total_chars > 100_000:
                    raise ValueError("Excel workbook text exceeds 100000 characters")
                rows.append((sheet.title, row_number, line))
        return rows
    finally:
        workbook.close()


def parse_pdf_pages(file_path: str, include_empty: bool = False) -> list[tuple[int, str]]:
    """Keep 1-based PDF page numbers with extractable text."""
    from PyPDF2 import PdfReader
    reader = PdfReader(file_path)
    if len(reader.pages)>200: raise ValueError('PDF exceeds 200 pages')
    pages=[(index,(page.extract_text() or '').strip()) for index,page in enumerate(reader.pages,start=1)]
    return pages if include_empty else [(index,content) for index,content in pages if content]


def split_text(text: str, chunk_size: int | None = None, chunk_overlap: int | None = None) -> list[str]:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    cs = chunk_size or settings.chunk_size
    co = settings.chunk_overlap if chunk_overlap is None else chunk_overlap
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=cs,
        chunk_overlap=co,
        separators=["\n\n", "\n", "。", ".", " ", ""],
    )
    return splitter.split_text(text)


def split_xlsx_rows(rows: list[tuple[str, int, str]]) -> list[tuple[str, dict]]:
    """Pack adjacent rows from one sheet while preserving the covered row range."""
    pieces = []
    lines: list[str] = []
    current_sheet = ""
    first_row = last_row = 0
    length = 0
    chunk_size = max(100, settings.chunk_size)

    def flush() -> None:
        nonlocal lines, length
        if lines:
            pieces.append(("\n".join(lines), {"sheet_name": current_sheet,
                                              "row_start": first_row, "row_end": last_row}))
        lines = []
        length = 0

    for sheet_name, row_number, line in rows:
        for part in split_text(line, chunk_size=chunk_size, chunk_overlap=0) if len(line) > chunk_size else [line]:
            if lines and (sheet_name != current_sheet or length + len(part) + 1 > chunk_size):
                flush()
            if not lines:
                current_sheet = sheet_name
                first_row = row_number
            lines.append(part)
            last_row = row_number
            length += len(part) + 1
    flush()
    return pieces


async def create_embeddings(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    pending_texts = list(texts)
    def encode():
        with _embedding_lock:
            model = _get_embedding_model()
            result = model.encode(pending_texts, normalize_embeddings=True)
            return [emb.tolist() for emb in result]
    # Avoid filling the general I/O thread pool with workers waiting on this lock.
    # Cancelling the await can cancel work still queued in the dedicated executor.
    context = contextvars.copy_context()
    return await asyncio.get_running_loop().run_in_executor(_embedding_executor, context.run, encode)


async def _process_document(
    db: AsyncSession,
    document_id: str,
    file_path: str,
    file_type: str,
) -> None:
    doc = await db.scalar(select(Document).where(Document.id == document_id))
    if doc is None:
        return
    if doc.status == 'superseded':
        return
    kb_id, filename = doc.knowledge_base_id, doc.filename
    old_ids = list((await db.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id))).all())
    new_ids = []
    committed = False
    extraction_warnings=[]
    try:
        if file_type.lower() == "pdf":
            pages = await asyncio.to_thread(parse_pdf_pages, file_path, True)
            ocr_metadata={}
            missing=[page for page,content in pages if not content]
            if missing and os.path.isfile(file_path):
                from app.services.pdf_ocr import extract_pdf_ocr
                recognized=await asyncio.to_thread(extract_pdf_ocr,file_path,missing)
                for page,row in recognized.get('pages',{}).items():
                    if not isinstance(row,dict) or not isinstance(row.get('text'),str) or not row['text'].strip(): continue
                    number=int(page)
                    if number not in missing: continue
                    pages=[(n,row['text'] if n==number else text) for n,text in pages]
                    ocr_metadata[number]={'ocr_used':True,'ocr_minimum_confidence':row.get('minimum_confidence')}
                    extraction_warnings.append(f'第{number}页使用本地OCR，文字、金额和阅读顺序须人工复核；最低识别置信度：{row.get("minimum_confidence")}'+('；识别结果已截断' if row.get('truncated') else ''))
                missing=[page for page,content in pages if not content]
            if missing:
                extraction_warnings.append('以下页未提取到文字，可能是扫描页或空白页，须OCR或人工核查：'+','.join(map(str,missing[:100]))
                    + ('（另有页面未列出）' if len(missing)>100 else ''))
            if sum(len(text) for _,text in pages)>100000: raise ValueError('PDF text exceeds 100000 characters')
            pieces = await asyncio.to_thread(lambda: [(chunk, {"page_number": page_number,**ocr_metadata.get(page_number,{})})
                                                     for page_number, content in pages
                                                     for chunk in split_text(content)])
        elif file_type.lower() in ("xlsx","csv"):
            rows = await asyncio.to_thread(parse_xlsx_rows if file_type.lower()=='xlsx' else parse_csv_rows, file_path)
            pieces = await asyncio.to_thread(split_xlsx_rows, rows)
            first_rows={}
            for sheet,row,line in rows: first_rows.setdefault(sheet,{'row':row,'text':line[:1000]})
            pieces=[(text,{**meta,'table_first_row_context':first_rows[meta['sheet_name']],
                           'header_confirmed':False}) for text,meta in pieces]
        else:
            full_text = await asyncio.to_thread(parse_file, file_path, file_type)
            chunks = await asyncio.to_thread(split_text, full_text) if full_text else []
            pieces = [(chunk, {}) for chunk in chunks]
        texts = [chunk for chunk, _ in pieces]
        if not texts:
            raise ValueError("Document has no extractable text")
        embeddings = await create_embeddings(texts)
        if len(embeddings) != len(texts):
            raise ValueError("Embedding count mismatch")
        new_ids = [str(uuid.uuid4()) for _ in texts]
        metadata = [{"document_id": document_id, "filename": filename, "chunk_index": i,
                     **location} for i, (_, location) in enumerate(pieces)]
        # Preserve the old SQL chunks and vectors until all new vectors have been accepted.
        await asyncio.to_thread(add_chunks, kb_id, new_ids, texts, embeddings, metadata)
        from app.services.identifier_index import delete_chunk_identifiers, index_chunk_identifiers
        await delete_chunk_identifiers(db, select(DocumentChunk.id).where(DocumentChunk.document_id == document_id))
        await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        for i, text in enumerate(texts):
            db.add(DocumentChunk(id=new_ids[i], document_id=document_id, chunk_index=i,
                content=text, chunk_metadata=json.dumps({**metadata[i], "knowledge_base_id": kb_id})))
        await db.flush()
        await index_chunk_identifiers(db, list(zip(new_ids, texts)))
        from app.models.document import DocumentExtractionAudit
        audit=await db.get(DocumentExtractionAudit,document_id)
        if audit is None: db.add(DocumentExtractionAudit(document_id=document_id,warnings=json.dumps(extraction_warnings,ensure_ascii=False)))
        else: audit.warnings=json.dumps(extraction_warnings,ensure_ascii=False)
        await db.execute(update(Document).where(Document.id == document_id).values(status="ready", chunks_count=len(texts)))
        await db.commit()
        committed = True
    except Exception:
        logger.exception("Document processing failed: %s", document_id)
        await db.rollback()
        try:
            await asyncio.to_thread(delete_chunk_ids, kb_id, new_ids)
        except Exception:
            logger.exception("Could not remove uncommitted vectors: %s", document_id)
        await db.execute(update(Document).where(Document.id == document_id).values(status="error", chunks_count=len(old_ids)))
        await db.commit()
    if committed:
        try:
            await asyncio.to_thread(delete_chunk_ids, kb_id, old_ids)
        except Exception:
            logger.exception("Stale vectors retained; rebuild index to clean up: %s", document_id)


async def process_document(db, document_id, file_path, file_type):
    from app.core.index_lock import lock_indexes
    kb_id = await db.scalar(select(Document.knowledge_base_id).where(Document.id == document_id))
    if kb_id is None:
        return
    async with lock_indexes([kb_id]):
        db.expire_all()
        await _process_document(db, document_id, file_path, file_type)

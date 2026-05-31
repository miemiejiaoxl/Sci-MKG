"""
Standalone script: extract DOI for literature_metadata records missing identifier_doi.

Workflow per file:
1. Read first N text blocks from content_list JSON
2. Call LLM to extract paper title + authors
3. Query CrossRef API with title
4. Verify title similarity > threshold
5. Reverse-verify: fetch paper title by DOI and compare
6. Update database with DOI (or mark -1 if unresolvable)

Records with identifier_doi = NULL are processed; those already set (including '-1') are skipped.

Usage:
    python scripts/extract_doi.py [--limit 50] [--dry-run]
"""

import argparse
import json
import logging
import os
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path

import httpx
from dotenv import load_dotenv
from openai import OpenAI
from sqlalchemy import create_engine, text

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

load_dotenv(Path(__file__).resolve().parent.parent / "backend" / ".env")

DB_URL = os.environ.get("POSTGRESQL_URL", "").replace("+asyncpg", "").replace("postgresql+asyncpg", "postgresql")
if "postgresql" not in DB_URL:
    DB_URL = DB_URL.replace("postgres://", "postgresql://")

LLM_BASE_URL = os.environ.get("LLM_BASE_URL")
LLM_API_KEY = os.environ.get("LLM_API_KEY")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.6-plus")

SIMILARITY_THRESHOLD = 0.75
REVERSE_VERIFY_THRESHOLD = 0.70
MAX_TEXT_BLOCKS = 8
CROSSREF_TIMEOUT = 15
DOI_UNRESOLVABLE = "-1"


def get_sync_db_url() -> str:
    url = DB_URL
    if "+asyncpg" in url:
        url = url.replace("+asyncpg", "")
    return url


def extract_title_from_content_list(content_list_path: str) -> str | None:
    path = Path(content_list_path)
    if not path.exists():
        return None
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None

    text_blocks = []
    for item in items[:MAX_TEXT_BLOCKS]:
        if item.get("type", "text") == "text":
            t = item.get("text", "") or item.get("content", "")
            if t.strip():
                text_blocks.append(t.strip())
    if not text_blocks:
        return None
    return "\n".join(text_blocks)


def llm_extract_title(header_text: str) -> str | None:
    if not LLM_BASE_URL or not LLM_API_KEY:
        logger.error("LLM_BASE_URL or LLM_API_KEY not set")
        return None

    client = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)
    prompt = (
        "From the following text (the beginning of a scientific paper), "
        "extract ONLY the paper title. Return just the title text, nothing else. "
        "If you cannot determine the title, return 'UNKNOWN'.\n\n"
        f"Text:\n{header_text[:2000]}"
    )
    try:
        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=200,
            extra_body={"enable_thinking": False},
        )
        title = resp.choices[0].message.content.strip().strip('"').strip("'")
        if title.upper() == "UNKNOWN" or len(title) < 5:
            return None
        return title
    except Exception as e:
        logger.warning("LLM call failed: %s", e)
        return None


def query_crossref(title: str) -> dict | None:
    url = "https://api.crossref.org/works"
    params = {"query.title": title, "rows": 3}
    headers = {"User-Agent": "Sci-MKG/1.0 (mailto:lfl@example.com)"}
    try:
        resp = httpx.get(url, params=params, headers=headers, timeout=CROSSREF_TIMEOUT)
        if resp.status_code != 200:
            return None
        data = resp.json()
        items = data.get("message", {}).get("items", [])
        return items[0] if items else None
    except Exception as e:
        logger.warning("CrossRef query failed: %s", e)
        return None


def title_similarity(a: str, b: str) -> float:
    a_norm = a.lower().strip()
    b_norm = b.lower().strip()
    return SequenceMatcher(None, a_norm, b_norm).ratio()


def reverse_verify_doi(doi: str, expected_title: str) -> bool:
    """Fetch the paper title by DOI from CrossRef and verify it matches."""
    url = f"https://api.crossref.org/works/{doi}"
    headers = {"User-Agent": "Sci-MKG/1.0 (mailto:lfl@example.com)"}
    try:
        resp = httpx.get(url, headers=headers, timeout=CROSSREF_TIMEOUT)
        if resp.status_code != 200:
            logger.warning("  Reverse verify: CrossRef returned %d for DOI %s", resp.status_code, doi)
            return False
        data = resp.json()
        title_parts = data.get("message", {}).get("title", [])
        if not title_parts:
            return False
        fetched_title = title_parts[0]
        sim = title_similarity(expected_title, fetched_title)
        logger.info("  Reverse verify: DOI title = %s (similarity: %.2f)", fetched_title[:80], sim)
        return sim >= REVERSE_VERIFY_THRESHOLD
    except Exception as e:
        logger.warning("  Reverse verify failed: %s", e)
        return False


def mark_unresolvable(file_id: int, engine, dry_run: bool):
    """Mark a record as unresolvable so it won't be retried."""
    if dry_run:
        logger.info("  [%d] — DRY RUN: would mark as unresolvable (-1)", file_id)
        return
    with engine.connect() as conn:
        conn.execute(
            text("UPDATE literature_metadata SET identifier_doi = :doi WHERE id = :id"),
            {"doi": DOI_UNRESOLVABLE, "id": file_id},
        )
        conn.commit()
    logger.info("  [%d] — marked as unresolvable (-1)", file_id)


def process_file(file_id: int, name: str, content_list_path: str, dry_run: bool, engine) -> bool:
    header_text = extract_title_from_content_list(content_list_path)
    if not header_text:
        logger.info("  [%d] %s — no text content, marking -1", file_id, name)
        mark_unresolvable(file_id, engine, dry_run)
        return False

    title = llm_extract_title(header_text)
    if not title:
        logger.info("  [%d] %s — LLM could not extract title, marking -1", file_id, name)
        mark_unresolvable(file_id, engine, dry_run)
        return False

    logger.info("  [%d] %s — extracted title: %s", file_id, name, title[:80])

    cr_result = query_crossref(title)
    if not cr_result:
        logger.info("  [%d] — no CrossRef result, marking -1", file_id)
        mark_unresolvable(file_id, engine, dry_run)
        return False

    cr_title_parts = cr_result.get("title", [])
    cr_title = cr_title_parts[0] if cr_title_parts else ""
    doi = cr_result.get("DOI", "")

    if not doi or not cr_title:
        logger.info("  [%d] — CrossRef result missing DOI or title, marking -1", file_id)
        mark_unresolvable(file_id, engine, dry_run)
        return False

    sim = title_similarity(title, cr_title)
    logger.info("  [%d] — CrossRef title: %s (similarity: %.2f)", file_id, cr_title[:80], sim)

    if sim < SIMILARITY_THRESHOLD:
        logger.info("  [%d] — similarity %.2f < %.2f, marking -1", file_id, sim, SIMILARITY_THRESHOLD)
        mark_unresolvable(file_id, engine, dry_run)
        return False

    if not reverse_verify_doi(doi, title):
        logger.info("  [%d] — reverse verification failed, marking -1", file_id)
        mark_unresolvable(file_id, engine, dry_run)
        return False

    if dry_run:
        logger.info("  [%d] — DRY RUN: would set DOI = %s", file_id, doi)
        return True

    with engine.connect() as conn:
        conn.execute(
            text("UPDATE literature_metadata SET identifier_doi = :doi WHERE id = :id"),
            {"doi": doi, "id": file_id},
        )
        conn.commit()
    logger.info("  [%d] — DOI set: %s", file_id, doi)
    return True


def main():
    parser = argparse.ArgumentParser(description="Extract DOI for literature without one")
    parser.add_argument("--limit", type=int, default=50, help="Max files to process")
    parser.add_argument("--dry-run", action="store_true", help="Don't write to DB")
    args = parser.parse_args()

    db_url = get_sync_db_url()
    if not db_url:
        logger.error("POSTGRESQL_URL not set in environment")
        sys.exit(1)

    engine = create_engine(db_url)

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, name, content_list_local_path FROM literature_metadata "
                "WHERE identifier_doi IS NULL AND content_list_local_path IS NOT NULL "
                "ORDER BY id LIMIT :limit"
            ),
            {"limit": args.limit},
        ).fetchall()

    logger.info("Found %d files without DOI (limit=%d)", len(rows), args.limit)

    success = 0
    for row in rows:
        file_id, name, cl_path = row[0], row[1], row[2]
        try:
            if process_file(file_id, name, cl_path, args.dry_run, engine):
                success += 1
        except Exception as e:
            logger.error("  [%d] %s — unexpected error: %s", file_id, name, e)
        time.sleep(1)

    logger.info("Done. %d/%d files got DOI assigned.", success, len(rows))


if __name__ == "__main__":
    main()

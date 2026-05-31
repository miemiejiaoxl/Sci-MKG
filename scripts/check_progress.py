import asyncio, sys
sys.path.insert(0, "backend")
from sqlalchemy import text
from app.database import get_session_factory

async def main():
    factory = get_session_factory()
    async with factory() as db:
        r = (await db.execute(text(
            "SELECT status, processed_files, failed_files, skipped_files, total_files FROM batches WHERE id=1"
        ))).first()
        print(f"Batch 1: status={r[0]} processed={r[1]} failed={r[2]} skipped={r[3]} total={r[4]}")

        bf = (await db.execute(text(
            "SELECT status, COUNT(*) FROM batch_files WHERE batch_id=1 GROUP BY status"
        ))).fetchall()
        for row in bf:
            print(f"  BatchFile {row[0]}: {row[1]}")

asyncio.run(main())

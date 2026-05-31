"""
修复批次计数和重复记录的脚本。

问题：
1. BatchFile 有 110 条重复记录（同一文件名出现两次）
2. Batch 记录的 processed_files/failed_files 计数不准确（并发竞态导致）
3. Batch status 仍为 "processing"（后端被杀前未完成）

修复：
1. 删除重复的 BatchFile 记录（保留 status=processed 的，或保留 id 较大的）
2. 从实际 BatchFile 记录重新计算 processed/failed/skipped 数量
3. 更新 Batch status 为 completed_with_errors（如有失败）或 completed
"""

import asyncio
import sys
sys.path.insert(0, "backend")

from sqlalchemy import text
from app.database import get_session_factory


async def fix():
    factory = get_session_factory()
    async with factory() as db:
        # Step 1: 查看当前状态
        row = (await db.execute(text(
            "SELECT id, total_files, processed_files, failed_files, skipped_files, status "
            "FROM batches ORDER BY id DESC LIMIT 1"
        ))).first()
        if not row:
            print("No batches found")
            return

        batch_id = row[0]
        print(f"Batch {batch_id}: total={row[1]}, processed={row[2]}, failed={row[3]}, skipped={row[4]}, status={row[5]}")

        # Step 2: 查找重复的 BatchFile 记录
        dupes = (await db.execute(text("""
            SELECT filename, COUNT(*) as cnt
            FROM batch_files
            WHERE batch_id = :bid
            GROUP BY filename
            HAVING COUNT(*) > 1
        """), {"bid": batch_id})).fetchall()
        print(f"\nDuplicate filenames: {len(dupes)}")

        # Step 3: 删除重复记录（保留 status='processed' 的，如果都一样则保留 id 最大的）
        deleted = 0
        for fname, cnt in dupes:
            rows = (await db.execute(text("""
                SELECT id, status FROM batch_files
                WHERE batch_id = :bid AND filename = :fname
                ORDER BY
                    CASE WHEN status = 'processed' THEN 0 ELSE 1 END,
                    id DESC
            """), {"bid": batch_id, "fname": fname})).fetchall()

            # 保留第一条（processed优先，然后id最大），删除其余
            keep_id = rows[0][0]
            for r in rows[1:]:
                await db.execute(text("DELETE FROM batch_files WHERE id = :id"), {"id": r[0]})
                deleted += 1

        print(f"Deleted {deleted} duplicate BatchFile records")

        # Step 4: 重新计算实际数量
        counts = (await db.execute(text("""
            SELECT
                COUNT(*) FILTER (WHERE status = 'processed') as processed,
                COUNT(*) FILTER (WHERE status = 'failed') as failed,
                COUNT(*) FILTER (WHERE status = 'skipped') as skipped,
                COUNT(*) as total
            FROM batch_files
            WHERE batch_id = :bid
        """), {"bid": batch_id})).first()

        processed, failed, skipped, total_bf = counts
        print(f"\nActual counts after dedup:")
        print(f"  processed: {processed}")
        print(f"  failed: {failed}")
        print(f"  skipped: {skipped}")
        print(f"  total BatchFile records: {total_bf}")

        # Step 5: 确定正确的 status (字段限制 20 字符)
        if failed > 0:
            new_status = "partial"
        else:
            new_status = "completed"

        # Step 6: 更新 Batch 记录
        await db.execute(text("""
            UPDATE batches SET
                processed_files = :processed,
                failed_files = :failed,
                skipped_files = :skipped,
                status = :status
            WHERE id = :bid
        """), {
            "processed": processed,
            "failed": failed,
            "skipped": skipped,
            "status": new_status,
            "bid": batch_id,
        })

        await db.commit()
        print(f"\nBatch updated: processed={processed}, failed={failed}, status={new_status}")
        print("Done! Restart backend and frontend to see correct numbers.")


if __name__ == "__main__":
    asyncio.run(fix())

"""Online backup:  python -m scripts.backup"""
import asyncio

from config import Settings
from database.session import Database


async def main() -> None:
    db = Database(Settings().db_file)
    try:
        print(await db.backup(db.path.parent / "backups"))
    finally:
        await db.dispose()


if __name__ == "__main__":
    asyncio.run(main())

"""Create the hybrid collection + payload indexes. Idempotent.   python -m scripts.init_qdrant"""
import asyncio

from app.services.qdrant_store import QdrantStore


async def main() -> None:
    store = QdrantStore()
    await store.ensure_collection()
    info = await store.client.get_collection(store.collection)
    print("Collection ready:", store.collection, "| points:", info.points_count)
    await store.client.close()


if __name__ == "__main__":
    asyncio.run(main())

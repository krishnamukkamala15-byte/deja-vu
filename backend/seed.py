"""CLI entrypoint to seed the 18 synthetic incidents into Hindsight."""

import asyncio
import json

from app.config import get_settings
from app.memory import HindsightMemoryService, MemoryServiceError, load_incidents_dataset


async def main() -> int:
    settings = get_settings()
    incidents = load_incidents_dataset(settings.incidents_data_path)
    service = HindsightMemoryService(settings=settings)
    try:
        result = await service.seed_incidents(incidents)
        print(json.dumps(result.model_dump(), indent=2))
        return 0
    except MemoryServiceError as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

import asyncio
from uuid import uuid4

from redis.exceptions import RedisError

from backend.shared.redis_client import create_redis_client


async def check_redis() -> None:

    redis = create_redis_client()

    test_key = f"tomato:diagnostic:{uuid4().hex}"

    try:
        connected = await redis.ping()

        if not connected:
            raise RuntimeError("Redis ping failed")

        print("Redis connection successful")
        print("PING: PONG")

        await redis.set(
            test_key,
            "Tomato AI",
            ex=30,
        )

        value = await redis.get(test_key)

        if value != "Tomato AI":
            raise RuntimeError("Redis read/write verification failed")

        print("Write operation: successful")
        print("Read operation: successful")
        print("Stored value:", value)

        ttl = await redis.ttl(test_key)

        if ttl <= 0:
            raise RuntimeError("Redis expiration verification failed")

        print("TTL:", ttl, "seconds")

        await redis.delete(test_key)

        exists = await redis.exists(test_key)

        if exists:
            raise RuntimeError("Redis deletion verification failed")

        print("Delete operation: successful")
        print("All Redis checks passed")

    except RedisError:
        raise SystemExit("Redis operation failed. Check connectivity.")

    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(check_redis())
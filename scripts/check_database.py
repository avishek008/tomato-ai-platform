import asyncio

from sqlalchemy import text

from backend.shared.database import engine


async def check_database():

    try:
        async with engine.connect() as connection:

            result = await connection.execute(
                text(
                    """
                    SELECT
                        current_database() AS database_name,
                        current_user AS database_user,
                        1 AS connection_status
                    """
                )
            )

            row = result.mappings().one()

            print("Database connection successful")
            print("Database:", row["database_name"])
            print("User:", row["database_user"])
            print("Connection status:", row["connection_status"])

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(check_database())
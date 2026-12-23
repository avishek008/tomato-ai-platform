import argparse
import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

from backend.gateway.budgets.reconciliation import (
    BudgetReconciler,
)

from backend.shared.database import (
    AsyncSessionLocal,
    engine,
)


logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s "
        "%(levelname)s "
        "%(name)s "
        "%(message)s"
    ),
)


logger = logging.getLogger(
    "tomato.budget_reconciliation"
)


def parse_arguments():

    parser = argparse.ArgumentParser(
        description="Tomato AI budget reconciliation"
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Mark expired reservations as pending",
    )

    parser.add_argument(
        "--watch",
        action="store_true",
        help="Run continuously",
    )

    parser.add_argument(
        "--interval",
        type=int,
        default=30,
        help="Seconds between scans",
    )

    parser.add_argument(
        "--batch-size",
        type=int,
        default=50,
        help="Maximum reservations per scan",
    )

    args = parser.parse_args()

    if args.interval < 1:

        parser.error(
            "Interval must be positive"
        )

    if not 1 <= args.batch_size <= 500:

        parser.error(
            "Batch size must be between 1 and 500"
        )

    return args


async def run_cycle(
    reconciler: BudgetReconciler,
    apply: bool,
):

    async with AsyncSessionLocal() as session:

        if apply:

            result = (
                await reconciler.reconcile_expired(
                    session
                )
            )

            logger.info(
                "Expired reservations processed=%s "
                "retained_inr=%s retained_tokens=%s",
                result.processed,
                result.retained_inr,
                result.retained_tokens,
            )

        summary = await reconciler.pending_summary(
            session
        )

        logger.info(
            "Pending reservations=%s "
            "reserved_inr=%s reserved_tokens=%s",
            summary.reservations,
            summary.reserved_inr,
            summary.reserved_tokens,
        )


async def main():

    args = parse_arguments()

    reconciler = BudgetReconciler(
        batch_size=args.batch_size,
    )

    logger.info(
        "Budget reconciliation started "
        "apply=%s watch=%s batch_size=%s",
        args.apply,
        args.watch,
        args.batch_size,
    )

    try:

        while True:

            try:

                await run_cycle(
                    reconciler,
                    args.apply,
                )

            except SQLAlchemyError as exc:

                logger.error(
                    "Database operation failed: %s",
                    type(exc).__name__,
                )

                if not args.watch:
                    raise SystemExit(1) from None

            if not args.watch:
                break

            await asyncio.sleep(
                args.interval
            )

    finally:

        await engine.dispose()

        logger.info(
            "Budget reconciliation stopped"
        )


if __name__ == "__main__":

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        print("\nReconciliation interrupted")
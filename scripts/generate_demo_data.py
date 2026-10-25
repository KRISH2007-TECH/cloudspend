from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import DATABASE_PATH, DEFAULT_DAYS, DEMO_SEED
from database.db import initialize_database, reset_demo_data
from src.demo_data import DEFAULT_SCENARIOS, generate_demo_records, save_demo_records


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic local CloudSpend demo records.")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--seed", type=int, default=DEMO_SEED)
    parser.add_argument("--database", default=str(DATABASE_PATH))
    parser.add_argument("--scenarios", nargs="*", choices=sorted(DEFAULT_SCENARIOS))
    parser.add_argument(
        "--reset-demo",
        action="store_true",
        help="Explicitly remove existing generated demo records before generating this batch.",
    )
    args = parser.parse_args()
    initialize_database(args.database)
    if args.reset_demo:
        removed = reset_demo_data(args.database, confirm=True)
        print(f"Removed {removed} existing demo records.")
    scenarios = set(args.scenarios) if args.scenarios is not None else None
    records = generate_demo_records(args.days, args.seed, scenarios)
    inserted = save_demo_records(args.database, records)
    print(f"Saved {inserted} demo records to {args.database}.")


if __name__ == "__main__":
    main()

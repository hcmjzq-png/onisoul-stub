"""Open a Siege window on the existing local-test backend."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.game_environments import Environments, profile_lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--hours", type=int, default=3, choices=range(1, 13))
    args = parser.parse_args()
    with profile_lock(args.config.parent / "switch.lock"):
        manager = Environments(args.config)
        manager.wait_health(18081, "local-test", seconds=5)
        for key, value in manager.local_env().items():
            os.environ[key] = value
        from app.business.gameplay import GameplayService
        from app.business.local_compat.local_siege import LocalSiege

        event = LocalSiege(GameplayService()).start(args.hours * 3600)
    print("Siege open until", datetime.fromtimestamp(event["end"]).astimezone().isoformat())


if __name__ == "__main__":
    main()

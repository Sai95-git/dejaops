"""Load PayNest's 14 past incidents into Hindsight (the company memory).

    python seed.py            # create the bank and load incidents (safe to re-run, no duplicates)
    python seed.py --reset    # delete the bank first: wipes post-mortems you saved in the demo
"""

import argparse
import sys
import time

from dejaops.config import ConfigError, load_settings
from dejaops.incidents import HISTORY
from dejaops.memory import HindsightMemory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete the bank before seeding")
    args = parser.parse_args()
    try:
        s = load_settings()
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 1

    memory = HindsightMemory(s.hindsight_base_url, s.hindsight_api_key, s.bank_id)
    try:
        if args.reset:
            try:
                memory.delete_bank()
                print("deleted old bank")
            except Exception:
                pass  # no bank yet
        memory.create_bank()
        started = time.time()
        memory.retain_incidents(HISTORY)
        print(f"retained {len(HISTORY)} incidents into bank '{s.bank_id}' in {time.time() - started:.1f}s")
    except Exception as exc:
        print(f"FAILED: {exc}\nCheck your keys and HINDSIGHT_BASE_URL, then re-run.")
        return 1
    print("Hindsight keeps consolidating in the background, so patterns get sharper over a minute or two.\n"
          "Next: python benchmark.py   then   streamlit run app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())

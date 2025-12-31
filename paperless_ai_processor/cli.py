from __future__ import annotations

import argparse
import atexit
import logging
import os
from pathlib import Path
import fcntl

from .config import ConfigError, load_config
from .runner import run_processor


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Paperless AI Processor")
    parser.add_argument(
        "--config",
        default="config.toml",
        help="Path to config file (default: config.toml)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    parser.add_argument(
        "--log-file",
        default="logs/paperless-ai.log",
        help="Path to log file (default: logs/paperless-ai.log)",
    )
    parser.add_argument(
        "--lock-file",
        default="logs/paperless-ai.lock",
        help="Path to lock file (default: logs/paperless-ai.lock)",
    )
    parser.add_argument(
        "--quiet-idle",
        action="store_true",
        help="Suppress logs when there is no work to do",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("run", help="Run AI processing based on tags")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    log_level = getattr(logging, args.log_level.upper(), logging.INFO)
    log_path = Path(args.log_file)
    os.makedirs(log_path.parent, exist_ok=True)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s\t%(levelname)s\t%(name)s\t%(message)s")
    )

    logging.basicConfig(level=log_level, handlers=[console_handler, file_handler])
    logger = logging.getLogger("paperless_ai_processor")

    lock_path = Path(args.lock_file)
    os.makedirs(lock_path.parent, exist_ok=True)
    lock_file = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_file.seek(0)
        existing_pid = lock_file.read().strip()
        logger.info(
            "Another instance is running (pid %s); exiting.",
            existing_pid or "unknown",
        )
        lock_file.close()
        return
    lock_file.seek(0)
    lock_file.truncate()
    lock_file.write(str(os.getpid()))
    lock_file.flush()

    def _cleanup_lock() -> None:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            lock_file.close()
        except OSError:
            pass

    atexit.register(_cleanup_lock)

    try:
        config = load_config(args.config)
    except FileNotFoundError:
        raise SystemExit(f"Config file not found: {args.config}")
    except ConfigError as exc:
        raise SystemExit(str(exc))

    if args.command == "run":
        try:
            run_processor(config, quiet_idle=args.quiet_idle)
        except Exception:
            logger.exception("Unhandled error in processing run.")
            raise


if __name__ == "__main__":
    main()

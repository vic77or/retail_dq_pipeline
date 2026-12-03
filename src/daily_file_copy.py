import argparse
import json
import logging
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any


# Project locations
PROJECT_FOLDER = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_FILE = PROJECT_FOLDER / "config" / "config.json"
LOG_FOLDER = PROJECT_FOLDER / "logs"


def configure_logging() -> Path:
    """
    Configure logging to both the console and a daily log file.
    """

    LOG_FOLDER.mkdir(parents=True, exist_ok=True)

    log_file = LOG_FOLDER / (
        f"daily_file_copy_{datetime.now():%Y%m%d}.log"
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

    return log_file


def load_config(config_file: Path) -> dict[str, Any]:
    """
    Load and validate the JSON configuration file.
    """

    if not config_file.exists():
        raise FileNotFoundError(
            f"Configuration file was not found: {config_file}"
        )

    with config_file.open("r", encoding="utf-8") as file:
        config = json.load(file)

    required_settings = [
        "source_folder",
        "destination_folder",
        "file_prefixes",
    ]

    missing_settings = [
        setting
        for setting in required_settings
        if setting not in config
    ]

    if missing_settings:
        raise ValueError(
            "Missing configuration settings: "
            + ", ".join(missing_settings)
        )

    if not isinstance(config["file_prefixes"], list):
        raise ValueError("'file_prefixes' must be a list.")

    if not config["file_prefixes"]:
        raise ValueError("'file_prefixes' cannot be empty.")

    return config


def resolve_configured_path(configured_path: str) -> Path:
    """
    Convert relative paths into paths relative to the project folder.

    Absolute paths and Windows UNC paths are kept as provided.
    """

    path = Path(configured_path)

    if path.is_absolute():
        return path

    return PROJECT_FOLDER / path


def destination_is_current(
    destination_file: Path,
    source_size: int,
    source_modified_time: float,
) -> bool:
    """
    Return True when the destination already contains the same file.
    """

    if not destination_file.exists():
        return False

    destination_stat = destination_file.stat()

    same_size = destination_stat.st_size == source_size

    same_modified_time = (
        int(destination_stat.st_mtime)
        == int(source_modified_time)
    )

    return same_size and same_modified_time


def copy_today_files(
    config: dict[str, Any],
    dry_run: bool = False,
) -> int:
    """
    Copy today's files whose names start with a configured prefix.
    """

    source_folder = resolve_configured_path(
        config["source_folder"]
    )

    destination_folder = resolve_configured_path(
        config["destination_folder"]
    )

    prefixes = tuple(config["file_prefixes"])
    overwrite_existing = config.get("overwrite_existing", False)
    minimum_file_age_seconds = config.get(
        "minimum_file_age_seconds",
        0,
    )

    today = datetime.now().date()
    found_prefixes: set[str] = set()

    counters = {
        "copied": 0,
        "skipped": 0,
        "too_new": 0,
        "failed": 0,
    }

    logging.info("Process started")
    logging.info("Source: %s", source_folder)
    logging.info("Destination: %s", destination_folder)
    logging.info("Processing date: %s", today.isoformat())
    logging.info("Prefixes: %s", ", ".join(prefixes))
    logging.info("Dry run: %s", dry_run)

    if not source_folder.exists():
        logging.error(
            "Source folder does not exist or is unavailable: %s",
            source_folder,
        )
        return 1

    if not source_folder.is_dir():
        logging.error(
            "The source path is not a directory: %s",
            source_folder,
        )
        return 1

    if not dry_run:
        try:
            destination_folder.mkdir(
                parents=True,
                exist_ok=True,
            )
        except OSError:
            logging.exception(
                "Could not access or create destination: %s",
                destination_folder,
            )
            return 1

    for source_file in source_folder.iterdir():
        try:
            if not source_file.is_file():
                continue

            matched_prefix = next(
                (
                    prefix
                    for prefix in prefixes
                    if source_file.name.startswith(prefix)
                ),
                None,
            )

            if matched_prefix is None:
                continue

            source_stat = source_file.stat()

            modified_date = datetime.fromtimestamp(
                source_stat.st_mtime
            ).date()

            if modified_date != today:
                continue

            file_age_seconds = time.time() - source_stat.st_mtime

            if file_age_seconds < minimum_file_age_seconds:
                logging.warning(
                    "Skipped because the file may still be uploading: %s",
                    source_file.name,
                )
                counters["too_new"] += 1
                continue

            found_prefixes.add(matched_prefix)

            destination_file = (
                destination_folder / source_file.name
            )

            if (
                destination_file.exists()
                and not overwrite_existing
            ):
                if destination_is_current(
                    destination_file,
                    source_stat.st_size,
                    source_stat.st_mtime,
                ):
                    reason = "same file is already present"
                else:
                    reason = "destination filename already exists"

                logging.info(
                    "Skipped %s because %s",
                    source_file.name,
                    reason,
                )

                counters["skipped"] += 1
                continue

            if dry_run:
                logging.info(
                    "[DRY RUN] Would copy: %s",
                    source_file.name,
                )
                counters["copied"] += 1
                continue

            temporary_file = destination_file.with_suffix(
                destination_file.suffix + ".tmp"
            )

            shutil.copy2(source_file, temporary_file)
            temporary_file.replace(destination_file)

            logging.info(
                "Copied successfully: %s",
                source_file.name,
            )

            counters["copied"] += 1

        except (OSError, PermissionError):
            logging.exception(
                "Failed to process: %s",
                source_file.name,
            )

            counters["failed"] += 1

    missing_prefixes = set(prefixes) - found_prefixes

    if missing_prefixes:
        logging.warning(
            "No file from today was found for prefixes: %s",
            ", ".join(sorted(missing_prefixes)),
        )

    logging.info(
        "Process completed | Copied: %d | Skipped: %d | "
        "Too new: %d | Failed: %d",
        counters["copied"],
        counters["skipped"],
        counters["too_new"],
        counters["failed"],
    )

    return 1 if counters["failed"] else 0


def parse_arguments() -> argparse.Namespace:
    """
    Read command-line arguments.
    """

    parser = argparse.ArgumentParser(
        description=(
            "Copy today's matching files into a destination folder."
        )
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_FILE,
        help="Path to the JSON configuration file.",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Display matching files without copying them.",
    )

    return parser.parse_args()


def main() -> int:
    """
    Main program entry point.
    """

    configure_logging()
    arguments = parse_arguments()

    try:
        config = load_config(arguments.config)

        return copy_today_files(
            config=config,
            dry_run=arguments.dry_run,
        )

    except Exception:
        logging.exception("Unexpected process error")
        return 1


if __name__ == "__main__":
    sys.exit(main())
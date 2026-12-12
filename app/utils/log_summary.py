"""
Log summary utilities.

This module provides logging summary functionality that can be safely imported
from anywhere without the __main__ module import issue.
"""

import os

from loguru import logger

from app.model.common import get_total_retry_attempts

# Global variable for log file path
_log_file_path: str | None = None


def set_log_file_path(path: str) -> None:
    """Set the log file path."""
    global _log_file_path
    _log_file_path = path
    logger.debug(f"Log file path set to: {_log_file_path}")


def get_log_file_path() -> str | None:
    """Get the current log file path."""
    return _log_file_path


def print_log_summary():
    """Print summary of warnings and errors from current log file and total retries."""
    logger.debug(f"print_log_summary called, _log_file_path = {_log_file_path}")
    if _log_file_path is None:
        logger.warning("No log file path available for summary")
        return

    warning_count = 0
    error_count = 0
    warning_lines = []
    error_lines = []

    TOKEN = " LOG SUMMARY "

    logger.info("=" * 25 + TOKEN + "=" * 25)
    # Use the current session's log file directly
    if os.path.exists(_log_file_path):
        try:
            with open(_log_file_path, encoding="utf-8") as f:
                for line_no, line in enumerate(f):
                    if "| WARNING |" in line:
                        warning_count += 1
                        warning_lines.append(
                            (line_no, line.split("| WARNING |")[1].strip())
                        )
                    elif "| ERROR |" in line:
                        error_count += 1
                        error_lines.append(
                            (line_no, line.split("| ERROR |")[1].strip())
                        )
        except Exception as e:
            logger.error(f"Error reading log file {_log_file_path}: {e}")

        # Print actual warning and error lines
        if warning_lines:
            logger.info("\033[33mWARNINGS:\033[0m")
            for line_no, line in warning_lines:
                logger.info(f"\t\033[33m{line_no}: {line}\033[0m")

        if error_lines:
            logger.info("\033[31mERRORS:\033[0m")
            for line_no, line in error_lines:
                logger.info(f"\t\033[31m{line_no}: {line}\033[0m")

        logger.info("-" * (50 + len(TOKEN)))

        # Print summary with colored output

        logger.info(f"Log file: \033[36m{_log_file_path}\033[0m")

        if warning_count > 0:
            logger.info(
                f"\tWarnings: \033[33m{warning_count}\033[0m"
            )  # Yellow for warnings
        else:
            logger.info("\tWarnings: \033[32m0\033[0m")  # Green for zero warnings

        if error_count > 0:
            logger.info(f"\tErrors: \033[31m{error_count}\033[0m")  # Red for errors
        else:
            logger.info("\tErrors: \033[32m0\033[0m")  # Green for zero errors

    # Print total retries for this session
    total_retries = get_total_retry_attempts()
    if total_retries > 0:
        logger.info(f"\tRetries: \033[33m{total_retries}\033[0m")  # Yellow for retries
    else:
        logger.info("\tRetries: \033[32m0\033[0m")  # Green for zero retries

    logger.info("=" * (50 + len(TOKEN)))

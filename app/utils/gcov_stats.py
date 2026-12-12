"""
Lightweight gcov coverage statistics collection.

This module provides functions to collect coverage statistics from gcov data,
compatible with AFL-COV's coverage reporting format.
"""

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from typing import Any

from loguru import logger


@dataclass
class GcovCoverageStats:
    """Coverage statistics from gcov/lcov.

    Attributes:
        lines_covered: Number of lines covered
        lines_total: Total number of lines
        branches_covered: Number of branches covered
        branches_total: Total number of branches
    """

    lines_covered: int
    lines_total: int
    branches_covered: int
    branches_total: int

    @property
    def l_per(self) -> float:
        """Line coverage percentage."""
        return (
            (self.lines_covered / self.lines_total * 100)
            if self.lines_total > 0
            else 0.0
        )

    @property
    def l_abs(self) -> int:
        """Line coverage absolute value (number of lines covered)."""
        return self.lines_covered

    @property
    def b_per(self) -> float:
        """Branch coverage percentage."""
        return (
            (self.branches_covered / self.branches_total * 100)
            if self.branches_total > 0
            else 0.0
        )

    @property
    def b_abs(self) -> int:
        """Branch coverage absolute value (number of branches covered)."""
        return self.branches_covered

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "l_per": self.l_per,
            "l_abs": self.l_abs,
            "b_per": self.b_per,
            "b_abs": self.b_abs,
        }

    def __str__(self) -> str:
        return f"lines: {self.l_per:.1f}% ({self.lines_covered}/{self.lines_total}), branches: {self.b_per:.1f}% ({self.branches_covered}/{self.branches_total})"


def collect_gcov_stats(
    project_dir: str,
    gcov_data_dir: str | None = None,
    exclude_pattern: str = "/usr/include/*",
) -> GcovCoverageStats | None:
    """Collect coverage statistics from gcov data using lcov.

    Uses snapshot mode to avoid conflicts with other processes sharing the same directory.
    Compatible with AFL-COV's coverage reporting format.

    Args:
        project_dir: Directory containing compiled code with gcov support (.gcno files)
        gcov_data_dir: Directory containing .gcda files. If None, uses project_dir.
        exclude_pattern: Pattern to exclude from coverage (default: "/usr/include/*")

    Returns:
        GcovCoverageStats object or None if collection fails.

    Example:
        >>> stats = collect_gcov_stats("/path/to/project")
        >>> if stats:
        ...     print(f"l_per={stats.l_per:.1f}, l_abs={stats.l_abs}")
        ...     print(f"b_per={stats.b_per:.1f}, b_abs={stats.b_abs}")
    """
    source_dir = gcov_data_dir if gcov_data_dir else project_dir
    snapshot_dir = None
    info_file = None
    filtered_file = None

    try:
        # Create snapshot to avoid conflicts
        snapshot_dir = tempfile.mkdtemp(prefix=f"gcov_{uuid.uuid4().hex[:8]}_")
        gcda_count = _copy_gcov_files(source_dir, snapshot_dir)
        if gcda_count == 0:
            logger.warning(f"No .gcda files found in {source_dir}")
            return None

        # Create temp file for coverage info
        with tempfile.NamedTemporaryFile(suffix=".info", delete=False) as f:
            info_file = f.name

        # Capture coverage with lcov (same as AFL-COV)
        capture_cmd = [
            "lcov",
            "--capture",
            "--directory",
            snapshot_dir,
            "--output-file",
            info_file,
            "--rc",
            "branch_coverage=1",  # Updated from deprecated lcov_branch_coverage
            "--ignore-errors",
            "source,mismatch,gcov,inconsistent",  # Ignore: missing source files, exception tag mismatch (lcov 2.x issue with C++ STL), gcov warnings, line/branch inconsistencies (llvm-cov gcov on macOS)
            "--quiet",
        ]
        if snapshot_dir != project_dir:
            capture_cmd.extend(["--base-directory", project_dir])

        result = subprocess.run(capture_cmd, capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            logger.warning(f"lcov capture failed: {result.stderr}")
            return None

        # Remove excluded patterns (same as AFL-COV)
        if exclude_pattern:
            with tempfile.NamedTemporaryFile(suffix=".info", delete=False) as f:
                filtered_file = f.name

            remove_cmd = [
                "lcov",
                "--remove",
                info_file,
                exclude_pattern,
                "--output-file",
                filtered_file,
                "--rc",
                "branch_coverage=1",
                "--ignore-errors",
                "source,mismatch,gcov,inconsistent",
                "--quiet",
            ]
            result = subprocess.run(
                remove_cmd, capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0:
                os.unlink(info_file)
                info_file = filtered_file
                filtered_file = None  # Prevent double cleanup in finally

        # Get summary (same format as AFL-COV)
        summary_cmd = [
            "lcov",
            "--summary",
            info_file,
            "--rc",
            "branch_coverage=1",
            "--ignore-errors",
            "source,mismatch,gcov,inconsistent",
        ]
        result = subprocess.run(summary_cmd, capture_output=True, text=True, timeout=30)

        if result.returncode != 0:
            logger.warning(f"lcov summary failed: {result.stderr}")
            return None

        return _parse_lcov_summary(result.stdout + result.stderr)

    except subprocess.TimeoutExpired:
        logger.warning("lcov command timed out")
        return None
    except FileNotFoundError:
        logger.warning("lcov not found")
        return None
    except Exception as e:
        logger.warning(f"Failed to collect coverage stats: {e}")
        return None
    finally:
        # Clean up all temp files to prevent leaks
        for tmp_file in [info_file, filtered_file]:
            if tmp_file and os.path.exists(tmp_file):
                try:
                    os.unlink(tmp_file)
                except OSError:
                    pass
        if snapshot_dir and os.path.exists(snapshot_dir):
            shutil.rmtree(snapshot_dir, ignore_errors=True)


def _copy_gcov_files(src_dir: str, dst_dir: str) -> int:
    """Copy .gcda and .gcno files preserving directory structure."""
    gcda_count = 0
    for root, _, files in os.walk(src_dir):
        for filename in files:
            if filename.endswith((".gcda", ".gcno")):
                src_file = os.path.join(root, filename)
                rel_path = os.path.relpath(src_file, src_dir)
                dst_file = os.path.join(dst_dir, rel_path)
                os.makedirs(os.path.dirname(dst_file), exist_ok=True)
                try:
                    shutil.copy2(src_file, dst_file)
                    if filename.endswith(".gcda"):
                        gcda_count += 1
                except (PermissionError, OSError):
                    continue
    return gcda_count


def _parse_lcov_summary(output: str) -> GcovCoverageStats | None:
    """Parse lcov --summary output (AFL-COV compatible format).

    Expected format:
        lines......: 51.8% (58 of 112 lines)
        branches...: 23.8% (38 of 160 branches)
    """
    lines_covered = lines_total = 0
    branches_covered = branches_total = 0

    # Parse lines: lines......: XX.X% (N of M lines)
    m = re.search(r"lines\.+:\s*[\d.]+%\s*\((\d+)\s+of\s+(\d+)", output)
    if m:
        lines_covered, lines_total = int(m.group(1)), int(m.group(2))

    # Parse branches: branches...: XX.X% (N of M branches)
    m = re.search(r"branches\.+:\s*[\d.]+%\s*\((\d+)\s+of\s+(\d+)", output)
    if m:
        branches_covered, branches_total = int(m.group(1)), int(m.group(2))

    if lines_total == 0:
        return None

    return GcovCoverageStats(
        lines_covered=lines_covered,
        lines_total=lines_total,
        branches_covered=branches_covered,
        branches_total=branches_total,
    )

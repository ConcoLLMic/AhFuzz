"""
Coverage management for the concolic execution.
"""

import copy
import json
import multiprocessing
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import dill
from loguru import logger

from app.agents.fuzzer_seed import FuzzerSeedManager
from app.agents.trace import TraceCollector


def format_line_numbers_compact(
    line_numbers: list[int], executable_lines: set[int] | None = None
) -> str:
    """Format line numbers as a compact string with ranges.

    Supports smart compression: if gaps between covered lines contain
    only non-executable lines, they are merged into a single range.

    Args:
        line_numbers: List of line numbers to format
        executable_lines: Set of executable line numbers (optional).
                         If provided, gaps with only non-executable lines are merged.

    Returns:
        Formatted string like "1, 5-9, 13" or "1-13" (if 2-4, 10-12 non-executable)

    Examples:
        >>> format_line_numbers_compact([1, 5, 6, 7, 8, 9, 13])
        '1, 5-9, 13'
        >>> format_line_numbers_compact([1, 5, 6, 7, 8, 9, 13], {1, 5, 6, 7, 8, 9, 13})
        '1-13'  # 2-4 and 10-12 are non-executable, so merge
    """
    if not line_numbers:
        return ""

    sorted_lines = sorted(line_numbers)

    def can_merge(prev_line: int, next_line: int) -> bool:
        """Check if two lines can be merged."""
        if next_line == prev_line + 1:
            return True
        if executable_lines is None:
            return False
        # Check if all lines between prev and next are non-executable
        for line in range(prev_line + 1, next_line):
            if line in executable_lines:
                return False
        return True

    ranges = []
    start = prev = sorted_lines[0]
    for line in sorted_lines[1:]:
        if can_merge(prev, line):
            prev = line
        else:
            if start == prev:
                ranges.append(str(start))
            else:
                ranges.append(f"{start}-{prev}")
            start = prev = line
    # Handle the last range
    if start == prev:
        ranges.append(str(start))
    else:
        ranges.append(f"{start}-{prev}")
    return ", ".join(ranges)


class Coverage:
    """Global coverage manager that tracks file coverage information."""

    _instance = None
    _save_process: multiprocessing.Process | None = None

    @classmethod
    def get_instance(
        cls,
        external_instr: bool = False,
        project_dir: str = None,
        output_dir: str = None,
    ):
        """Get singleton instance of Coverage."""
        if cls._instance is None:
            cls._instance = Coverage(external_instr, project_dir, output_dir)
        return cls._instance

    def __init__(
        self,
        external_instr: bool = False,
        project_dir: str = None,
        output_dir: str = None,
    ):
        """Initialize the coverage manager."""
        if Coverage._instance is not None:
            raise RuntimeError("Use Coverage.get_instance() instead of constructor")
        self.external_instr: bool = external_instr
        self.project_dir = (
            os.path.abspath(project_dir) if project_dir is not None else os.getcwd()
        )
        self.file2cov: dict[str, TraceCollector] = (
            {}
        )  # absolute file path -> trace collector
        output_dir = output_dir if output_dir is not None else os.getcwd()
        self.report_output_dir: str = os.path.join(output_dir, "coverage")

    def get_file_coverage(self, file_path) -> TraceCollector | None:
        """Get a TraceCollector for a specific file.

        Args:
            file_path (str): The file path (can be absolute or relative) to get coverage for

        Returns:
            TraceCollector: The trace collector for the file
        """
        # Normalize the path and convert to absolute path
        file_path = os.path.normpath(file_path)
        if os.path.isabs(file_path):
            # Already absolute path
            abs_file_path = file_path
        else:
            # Relative path: join with project_dir to get absolute path
            abs_file_path = os.path.abspath(os.path.join(self.project_dir, file_path))

        if self.should_exclude(abs_file_path):
            return None
        if abs_file_path not in self.file2cov:
            self.file2cov[abs_file_path] = TraceCollector(
                abs_file_path, self.external_instr
            )
        return self.file2cov.get(abs_file_path)

    def should_exclude(self, file_path: str) -> bool:
        # Only exclude system directories - use trailing slash to avoid matching
        return (
            self.external_instr
            and os.path.isabs(file_path)
            and file_path.startswith(("/usr/", "/lib/", "/include/"))
        )

    def collect_trace(
        self,
        file_path,
        trace,
        target_lines: tuple[int, int] | tuple[None, None] = (None, None),
        add_coverage: bool = True,
    ) -> tuple[int, list[int], bool, str]:
        """Collect trace information for a file.

        Args:
            file_path (str): The file path (can be absolute or relative) to collect trace for
            trace (str): The trace information
            target_lines (tuple[int, int] | tuple[None, None]): The target line range (of file_path) to reach
            add_coverage (bool): Whether to add coverage information

        Returns:
            - The number of new covered lines,
            - List of newly covered line numbers,
            - Whether the target lines are covered (return True if target_lines is None),
            - The execution summary
        """
        assert not (
            target_lines != (None, None) and not add_coverage
        ), "add_coverage should be True if target_lines is specified"
        file_path = os.path.normpath(file_path)
        if self.should_exclude(file_path):
            return 0, [], False, ""
        tc = self.get_file_coverage(file_path)
        if tc:
            return tc.collect_trace(trace, target_lines, add_coverage)
        else:
            logger.error(f"Coverage information not available for file: {file_path}")
            return 0, [], False, ""

    def sync_with_fuzzer_seeds(
        self,
        fuzzer_seed_manager: FuzzerSeedManager,
    ) -> dict[str, list[int]]:
        """Update coverage information with fuzzer seeds.

        Args:
            fuzzer_seed_manager: The fuzzer seed manager to sync with

        Returns:
            {file_path: list of newly covered line numbers}
        """
        new_covered_lines: dict[str, list[int]] = {}
        for file_path in fuzzer_seed_manager.get_all_files():
            if self.should_exclude(file_path):
                continue
            line_coverage: dict[int, int] = (
                fuzzer_seed_manager.get_line_coverage_for_file(file_path)
            )
            tc: TraceCollector | None = self.get_file_coverage(file_path)
            if tc:
                new_line_numbers = tc.update_coverage(line_coverage)
                if new_line_numbers:
                    new_covered_lines[file_path] = new_line_numbers
            else:
                logger.error(
                    f"Coverage information not available for file: {file_path}"
                )
                continue
        return new_covered_lines

    def has_coverage_for(self, file_path):
        """Check if we have coverage information for a file.

        Args:
            file_path (str): The file path (can be absolute or relative) to check

        Returns:
            bool: Whether we have coverage information
        """
        # Normalize the path and convert to absolute path
        file_path = os.path.normpath(file_path)
        if os.path.isabs(file_path):
            abs_file_path = file_path
        else:
            abs_file_path = os.path.abspath(os.path.join(self.project_dir, file_path))
        return abs_file_path in self.file2cov

    def get_all_files(self):
        """Get all files with coverage information.

        Returns:
            list: List of file paths
        """
        return list(self.file2cov.keys())

    def _save_to_file_process(self, file_path: str, data: dict) -> None:
        """Save coverage data in a separate process.

        Args:
            file_path (str): Path to save the coverage data
            data (dict): Data to save
        """
        try:
            start_time = time.time()

            with open(file_path, "wb") as f:
                dill.dump(
                    data,
                    f,
                    protocol=dill.HIGHEST_PROTOCOL,
                    recurse=True,
                    byref=False,
                )

            elapsed_time = time.time() - start_time
            logger.info(
                f"Coverage data saved to {file_path} in {elapsed_time:.2f} seconds"
            )
        except Exception as e:
            logger.error(f"Failed to save coverage data: {e}")

    def save_to_file(self, file_path: str, async_save: bool = True) -> bool:
        """Save the coverage data to a file using dill.

        Args:
            file_path (str): Path to save the coverage data
            async_save (bool): Whether to save in a separate process

        Returns:
            bool: Whether the save was successful
        """
        try:
            # Prepare data to save with deep copy
            data_to_save = {
                "file2cov": copy.deepcopy(self.file2cov),
            }

            if async_save:
                # Wait for previous save process to complete if it exists
                if (
                    Coverage._save_process is not None
                    and Coverage._save_process.is_alive()
                ):
                    Coverage._save_process.join()

                # Start new save process with current data
                Coverage._save_process = multiprocessing.Process(
                    target=self._save_to_file_process, args=(file_path, data_to_save)
                )
                Coverage._save_process.start()
                logger.info(f"Started async save process for {file_path}")
                return True
            else:
                # Synchronous save
                start_time = time.time()

                with open(file_path, "wb") as f:
                    dill.dump(
                        data_to_save,
                        f,
                        protocol=dill.HIGHEST_PROTOCOL,
                        recurse=True,
                        byref=False,
                    )

                elapsed_time = time.time() - start_time
                logger.info(
                    f"Coverage data saved to {file_path} in {elapsed_time:.2f} seconds"
                )
                return True
        except Exception as e:
            logger.error(f"Failed to save coverage data: {e}")
            return False

    @classmethod
    def load_from_file(cls, file_path):
        """Load coverage data from a file using dill.

        Args:
            file_path (str): Path to load the coverage data from

        Returns:
            Coverage: A new Coverage instance with the loaded data
        """
        try:
            start_time = time.time()

            with open(file_path, "rb") as f:
                loaded_data = dill.load(f)
                instance = cls.get_instance()
                instance.file2cov = loaded_data["file2cov"]
                cls._instance = instance

            elapsed_time = time.time() - start_time
            logger.info(
                f"Coverage data loaded from {file_path} in {elapsed_time:.2f} seconds"
            )
            return cls._instance
        except Exception as e:
            logger.error(f"Failed to load coverage data: {e}")
            return cls.get_instance()

    @classmethod
    def collect_trace_from_gcov(cls, gcov_dir: str) -> str:
        """
        Collect coverage information from gcov directory.

        Args:
            gcov_dir: The directory containing the gcov output

        Returns:
            json gcov result
        """
        import subprocess as sp

        try:
            logger.info(f"Collecting coverage from GCOV: {gcov_dir}")
            # Generate JSON gcov report
            result = sp.run(
                [
                    "gcovr",
                    "--json",
                    "-",
                    "-r",
                    gcov_dir,
                    "--filter",
                    r".*\.(c|cc|cpp|cxx|h|hpp|y|l)$",  # Only C/C++ files
                ],
                capture_output=True,
                text=True,
            )

            # Clear coverage data for the next run
            sp.run(f"find {gcov_dir} -name '*.gcda' -delete", shell=True)

            return result.stdout

        except Exception as e:
            logger.error(f"Failed to load coverage data from {gcov_dir}: {e}")
            return '{"files": []}'  # Return empty JSON string, not dict

    def generate_coverage_report(self) -> str | None:
        """
        Generate HTML coverage report.

        Returns:
            Path to index.html or None if generation failed
        """
        try:
            report = CoverageReport(self.project_dir, self.report_output_dir)
            report.build_tree_from_coverage(self.file2cov)
            return report.generate_report()

        except Exception as e:
            logger.error(f"Failed to generate coverage report: {e}")
            return None

    def get_coverage_summary(self, changed_files: dict[str, list[int]] = None) -> str:
        """
        Get coverage summary from the JSON index, optionally filtered by changed files.

        Args:
            changed_files: Dict mapping file paths to list of new line numbers covered (only show subtree containing these files).
                           If None, show least covered 10 files.

        Returns:
            If changed_files is provided: Summary of hierarchical subtree of changed files with diff and line numbers
            If changed_files is None: Summary of coverage of 10 least covered files

        Note:
            Files in changed_files that don't exist in the coverage index will be silently ignored.
            If all files are non-existent, returns empty string.
        """
        json_index_path = os.path.join(self.report_output_dir, "coverage_index.json")

        if not os.path.exists(json_index_path):
            return ""

        def get_rel_path(node: dict, path_prefix: str = "") -> str:
            return (
                os.path.join(path_prefix, node["name"]) if path_prefix else node["name"]
            )

        try:
            with open(json_index_path) as f:
                index_data = json.load(f)

            root_stats = index_data["stats"]
            summary = ""

            # First, generate Updated Coverage section if there are changed files
            if changed_files:  # Build subtree of changed files
                # Normalize path and build diff mapping
                file_filter = set()
                file_diff: dict[str, list[int]] = (
                    {}
                )  # rel_path -> list of new line numbers
                for file_path, new_line_numbers in changed_files.items():
                    rel_path = _normalize_path(self.project_dir, file_path)
                    file_filter.add(rel_path)
                    file_diff[rel_path] = new_line_numbers

                def should_include_node(
                    node: dict, path_prefix: str = "", is_root: bool = True
                ) -> bool:
                    if node["is_file"]:
                        # File: include if in changed_files
                        rel_path = get_rel_path(node, path_prefix)
                        return rel_path in file_filter
                    else:
                        # Directory: include if any child is included (recursive)
                        current_path = (
                            path_prefix if is_root else get_rel_path(node, path_prefix)
                        )
                        for child_name, child in node.get("children", {}).items():
                            if should_include_node(child, current_path, is_root=False):
                                return True
                        return False

                def calc_node_diff(
                    node: dict, path_prefix: str = "", is_root: bool = True
                ) -> int:
                    """Calculate total new lines covered for a node (file or directory)."""
                    if node["is_file"]:
                        rel_path = get_rel_path(node, path_prefix)
                        line_numbers = file_diff.get(rel_path, [])
                        return len(line_numbers)
                    else:
                        # Directory: sum up all children's diff
                        total_diff = 0
                        current_path = (
                            path_prefix if is_root else get_rel_path(node, path_prefix)
                        )
                        for child in node.get("children", {}).values():
                            if should_include_node(child, current_path, is_root=False):
                                total_diff += calc_node_diff(
                                    child, current_path, is_root=False
                                )
                        return total_diff

                def get_node_line_numbers(
                    node: dict, path_prefix: str = "", is_root: bool = True
                ) -> list[int]:
                    """Get the list of new line numbers for a file node."""
                    if node["is_file"]:
                        rel_path = get_rel_path(node, path_prefix)
                        return file_diff.get(rel_path, [])
                    return []

                def get_executable_lines_for_file(
                    file_rel_path: str,
                ) -> set[int] | None:
                    """Get executable lines for a file for smart compression."""
                    abs_path = os.path.join(self.project_dir, file_rel_path)
                    tc = self.file2cov.get(abs_path)
                    if tc and tc._executable_real_lines:
                        return tc._executable_real_lines
                    return None

                def format_tree(
                    node: dict,
                    path_prefix: str = "",
                    indent: int = 0,
                    is_root: bool = True,
                ) -> str:
                    """Format node as hierarchical tree string with diff."""
                    output = []

                    # Format current node
                    stats = node["stats"]
                    node_name = (
                        node["name"]
                        if node["name"] != "."
                        else os.path.basename(self.project_dir)
                    )
                    # Add trailing slash for directories
                    if not node["is_file"]:
                        node_name += "/"

                    # Calculate diff for this node
                    node_diff = calc_node_diff(node, path_prefix, is_root)
                    prev_covered = stats["lines_covered"] - node_diff
                    total = stats["lines_total"]
                    curr_covered = stats["lines_covered"]

                    if node_diff > 0:
                        if prev_covered < 0:
                            logger.error(
                                f"prev_covered < 0: {prev_covered}, total: {total}"
                            )
                        prev_pct = (prev_covered / total * 100) if total > 0 else 0
                        curr_pct = stats["coverage_%"]
                        coverage_str = f"(+{node_diff}) {curr_covered}/{total} ({prev_pct:.0f}%→{curr_pct:.0f}%)"
                    else:
                        coverage_str = (
                            f"{curr_covered}/{total} ({stats['coverage_%']:.0f}%)"
                        )

                    # For file nodes with new coverage, append line numbers to same line
                    line_numbers_str = ""
                    if node["is_file"] and node_diff > 0:
                        line_numbers = get_node_line_numbers(node, path_prefix, is_root)
                        if line_numbers:
                            file_rel_path = get_rel_path(node, path_prefix)
                            executable = get_executable_lines_for_file(file_rel_path)
                            line_numbers_str = f": [{format_line_numbers_compact(line_numbers, executable)}]"

                    if indent == 0:  # Root node
                        output.append(f"{node_name}: {coverage_str}{line_numbers_str}")
                    else:
                        prefix = "│   " * (indent - 1) + "├── "
                        output.append(
                            f"{prefix}{node_name}: {coverage_str}{line_numbers_str}"
                        )

                    # Recursively format children if directory
                    if not node["is_file"]:
                        current_path = (
                            path_prefix if is_root else get_rel_path(node, path_prefix)
                        )
                        for child_name, child in sorted(
                            node.get("children", {}).items()
                        ):
                            if should_include_node(child, current_path, is_root=False):
                                child_output = format_tree(
                                    child, current_path, indent + 1, is_root=False
                                )
                                if child_output:
                                    output.append(child_output)

                    return "\n".join(output)

                if should_include_node(index_data):
                    summary += (
                        f"\n### Updated Coverage ({len(file_filter)} files changed)\n"
                    )
                    summary += "_Format: (+new) covered/total (old%→new%) [new line numbers]; '[new line numbers]' are only shown in file nodes and are compressed (e.g. [1,2,3]→[1-3], ranges may span non-executable lines)_\n"
                    summary += format_tree(index_data) + "\n"

            else:
                # Then, generate Accumulated Overall Coverage section
                summary += "\n## Accumulated Overall Coverage\n"
                summary += f"Covered: {root_stats['lines_covered']}/{root_stats['lines_total']} lines ({root_stats['coverage_%']:.0f}%)"

                # Show first-level children coverage
                if index_data.get("children"):
                    children = index_data["children"]
                    # Sort by coverage percentage (ascending)
                    sorted_children = sorted(
                        children.items(), key=lambda x: x[1]["stats"]["coverage_%"]
                    )
                    for name, child in sorted_children:
                        child_stats = child["stats"]
                        suffix = "/" if not child["is_file"] else ""
                        summary += f"\n  - {name}{suffix}: {child_stats['lines_covered']}/{child_stats['lines_total']} ({child_stats['coverage_%']:.0f}%)"

                # Show 10 least covered files
                def collect_all_files(
                    node: dict, path_prefix: str = "", is_root: bool = True
                ) -> list[tuple[str, dict]]:
                    """Collect all file nodes."""
                    files = []
                    if node["is_file"]:
                        full_path = (
                            os.path.join(path_prefix, node["name"])
                            if path_prefix
                            else node["name"]
                        )
                        return [(full_path, node)]

                    for child_name, child in node.get("children", {}).items():
                        child_prefix = (
                            path_prefix if is_root else get_rel_path(node, path_prefix)
                        )
                        files.extend(
                            collect_all_files(child, child_prefix, is_root=False)
                        )
                    return files

                all_files = collect_all_files(index_data)
                summary += "\n\n### Coverage by File (10 least covered now):"
                sorted_files = sorted(
                    all_files, key=lambda x: x[1]["stats"]["coverage_%"], reverse=False
                )[:10]
                for file_path, file_node in sorted_files:
                    stats = file_node["stats"]
                    summary += f"\n- {file_path}: {stats['lines_covered']}/{stats['lines_total']} lines ({stats['coverage_%']:.0f}%)"

            return summary

        except Exception as e:
            logger.warning(f"Failed to read coverage JSON index: {e}")
            return ""


@dataclass
class CoverageStats:
    """Coverage statistics for a file or directory."""

    lines_covered: int = 0
    lines_total: int = 0

    @property
    def coverage_percent(self) -> float:
        """Calculate coverage percentage."""
        if self.lines_total == 0:
            return 0.0
        return (self.lines_covered / self.lines_total) * 100

    def __add__(self, other: "CoverageStats") -> "CoverageStats":
        """Add two coverage stats together."""
        return CoverageStats(
            lines_covered=self.lines_covered + other.lines_covered,
            lines_total=self.lines_total + other.lines_total,
        )


@dataclass
class CoverageNode:
    """Node in the coverage tree representing a file or directory."""

    name: str
    path: str
    is_file: bool
    stats: CoverageStats = field(default_factory=CoverageStats)
    children: dict[str, "CoverageNode"] = field(default_factory=dict)
    parent: Optional["CoverageNode"] = field(default=None, repr=False)

    # For files: line-by-line coverage data
    line_coverage: dict[int, int] = field(default_factory=dict)
    line_content: dict[int, str] = field(default_factory=dict)
    # For files: set of executable line numbers (from tree-sitter AST analysis)
    executable_lines: set[int] = field(default_factory=set)

    def add_child(self, child: "CoverageNode") -> None:
        """Add a child node."""
        self.children[child.name] = child
        child.parent = self

    def get_or_create_child(self, name: str, is_file: bool) -> "CoverageNode":
        """Get or create a child node."""
        if name not in self.children:
            if self.path == "." or self.path == "":
                child_path = name  # root
            else:
                child_path = os.path.join(self.path, name)
            child = CoverageNode(name=name, path=child_path, is_file=is_file)
            self.add_child(child)
        return self.children[name]

    def update_stats_recursive(self) -> CoverageStats:
        """Recursively update statistics from children."""
        if self.is_file:
            # For files, stats are already set
            return self.stats

        # For directories, aggregate from children
        total_stats = CoverageStats()
        for child in self.children.values():
            child_stats = child.update_stats_recursive()
            total_stats = total_stats + child_stats

        self.stats = total_stats
        return total_stats

    def get_sorted_children(self) -> list["CoverageNode"]:
        """Get children sorted by directories first, then by coverage."""
        dirs = [c for c in self.children.values() if not c.is_file]
        files = [c for c in self.children.values() if c.is_file]

        # Sort directories by name
        dirs.sort(key=lambda x: x.name)
        # Sort files by coverage percentage (ascending)
        files.sort(key=lambda x: (x.stats.coverage_percent, x.name))

        return dirs + files


class CoverageReport:
    """Generate simple coverage reports, similar to GCov HTML."""

    def __init__(self, project_dir: str, output_dir: str):
        """
        Initialize the coverage report generator.

        Args:
            project_dir: Root directory of the project
            output_dir: Directory to store generated HTML reports
        """
        self.project_dir = os.path.abspath(project_dir)
        self.output_dir = os.path.abspath(output_dir)
        self.root = CoverageNode(
            name=os.path.basename(self.project_dir), path=".", is_file=False
        )

    def build_tree_from_coverage(self, file2cov: dict[str, TraceCollector]) -> None:
        """
        Build the coverage tree from Coverage.file2cov data.

        Args:
            file2cov: Dictionary mapping file paths to TraceCollector objects
        """
        for file_path, trace_collector in file2cov.items():
            if file_path.endswith((".h", ".hpp")):  # Skip header files
                continue
            self._add_file_to_tree(file_path, trace_collector)

        # Update all statistics recursively
        self.root.update_stats_recursive()

    def _add_file_to_tree(
        self, file_path: str, trace_collector: TraceCollector
    ) -> None:
        """Add a file and its coverage data to the tree."""
        rel_path = _normalize_path(self.project_dir, file_path)
        parts = Path(rel_path).parts

        # Navigate/create tree structure
        current_node = self.root
        for i, part in enumerate(parts):
            is_file = i == len(parts) - 1
            current_node = current_node.get_or_create_child(part, is_file)

        # Add coverage data to the file node
        real_line_cov = trace_collector.get_real_line_coverage()
        begin_copyright = trace_collector.begin_copyright_lines
        current_node.line_coverage = {
            line_no: cov
            for line_no, cov in real_line_cov.items()
            if line_no > begin_copyright
        }

        # Add line content, excluding copyright lines
        for line_no, content in trace_collector.line2code.items():
            real_line = trace_collector.real_line2line.get(line_no, -1)
            if real_line > begin_copyright and real_line > 0:
                current_node.line_content[real_line] = content

        # Get executable lines from tree-sitter AST analysis (excluding copyright lines)
        executable_lines = trace_collector._executable_real_lines
        current_node.executable_lines = {
            line for line in executable_lines if line > begin_copyright
        }

        # Calculate stats for this file using only executable lines
        if current_node.executable_lines:
            # Use tree-sitter analysis: only count executable lines
            lines_covered = sum(
                1
                for line in current_node.executable_lines
                if current_node.line_coverage.get(line, 0) > 0
            )
            lines_total = len(current_node.executable_lines)
        else:
            # Fallback if no structural info available
            lines_covered = sum(
                1 for cov in current_node.line_coverage.values() if cov > 0
            )
            lines_total = len(current_node.line_coverage)
        current_node.stats = CoverageStats(
            lines_covered=lines_covered, lines_total=lines_total
        )

    def generate_report(self) -> str:
        """
        Generate complete HTML coverage report.

        Returns:
            Path to the index.html file
        """
        os.makedirs(self.output_dir, exist_ok=True)

        self._generate_node_html(self.root, "index.html")

        self._generate_json_index()

        index_path = os.path.join(self.output_dir, "index.html")
        return index_path

    def _generate_node_html(self, node: CoverageNode, filename: str) -> None:
        """Generate HTML file for a node (directory or file)."""
        if node.is_file:
            html = self._generate_file_html(node)
        else:
            html = self._generate_directory_html(node)

        output_path = os.path.join(self.output_dir, filename)
        with open(output_path, "w") as f:
            f.write(html)

        # Recursively generate HTML for all children (both files and dirs)
        if not node.is_file:
            for child in node.children.values():
                child_filename = self._get_node_filename(child)
                self._generate_node_html(child, child_filename)

    def _get_node_filename(self, node: CoverageNode) -> str:
        """Get the HTML filename for a node."""
        if node == self.root:
            return "index.html"

        # Build path from root
        parts = []
        current = node
        while current.parent is not None and current != self.root:
            parts.append(current.name)
            current = current.parent
        parts.reverse()

        # Create filename
        if node.is_file:
            return "_".join(parts) + ".html"
        else:
            return "_".join(parts) + "_index.html"

    def _generate_breadcrumb(self, node: CoverageNode) -> str:
        """Generate breadcrumb navigation with HTML links."""
        parts = []
        current = node
        while current is not None:
            parts.append((current.name, self._get_node_filename(current)))
            current = current.parent
            if current == self.root:
                parts.append((current.name, "index.html"))
                break
        parts.reverse()

        breadcrumb = " / ".join(
            f'<a href="{filename}">{name}</a>' if i < len(parts) - 1 else name
            for i, (name, filename) in enumerate(parts)
        )
        return breadcrumb

    def _generate_directory_html(self, node: CoverageNode) -> str:
        """Generate HTML for a directory node."""
        # Generate list items for children
        items = []
        for child in node.get_sorted_children():
            child_type = "DIR" if not child.is_file else "FILE"
            child_filename = self._get_node_filename(child)

            items.append(
                f'  <li><a href="{child_filename}">[{child_type}] {child.name}</a> '
                f"({child.stats.lines_covered}/{child.stats.lines_total} lines, "
                f"{child.stats.coverage_percent:.2f}%)</li>"
            )

        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{node.name}</title></head><body>
<h1>Coverage Report: {node.name}</h1>
<p>Path: {self._generate_breadcrumb(node)}</p>
<p>Coverage: {node.stats.lines_covered}/{node.stats.lines_total} lines ({node.stats.coverage_percent:.0f}%)</p>
<h2>Contents:</h2>
<ul>
{chr(10).join(items)}
</ul>
</body></html>"""
        return html

    def _generate_file_html(self, node: CoverageNode) -> str:
        """Generate HTML for a file node with annotated source code."""
        # Generate source code lines
        source_lines = []
        for line_no in sorted(node.line_content.keys()):
            content = node.line_content[line_no]
            cov_count = node.line_coverage.get(line_no, -1)
            is_executable = line_no in node.executable_lines

            if is_executable:
                # Executable line: show coverage status
                if cov_count > 0:
                    cov_marker = f"+({cov_count})"
                else:
                    cov_marker = "--"
            else:
                # Non-executable line (comments, empty lines, etc.): show blank
                cov_marker = "     "

            # No HTML escaping - content is displayed as plain text inside <pre>
            source_lines.append(f"{line_no:4d} | {cov_marker:6s} | {content}")

        # HTML with clickable breadcrumb, code in <pre> for plain text display
        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{node.name}</title></head><body>
<h1>File: {node.name}</h1>
<p>Path: {self._generate_breadcrumb(node)}</p>
<p>Coverage: {node.stats.lines_covered}/{node.stats.lines_total} lines ({node.stats.coverage_percent:.0f}%)</p>
<pre>
<p>Hint: Second column "# Seeds" means the number of seeds that cover this line. It has three values:
    1. "+(N)": N seeds cover this line
    2. "--" (two dashes): no seed covers this line (but it is executable)
    3. "    " (empty): this line is not executable (e.g., comments, empty lines, declarations)
</p>
Line |# Seeds | Code
-----+--------+{"-"*60}
{chr(10).join(source_lines)}
</pre>
</body></html>"""
        return html

    def _generate_json_index(self) -> None:
        """Generate JSON index for quick lookups."""

        def node_to_dict(node: CoverageNode) -> dict:
            return {
                "name": node.name,
                "path": node.path,
                "is_file": node.is_file,
                "stats": {
                    "lines_covered": node.stats.lines_covered,
                    "lines_total": node.stats.lines_total,
                    "coverage_%": round(node.stats.coverage_percent, 2),
                },
                "children": {
                    name: node_to_dict(child) for name, child in node.children.items()
                },
            }

        index_data = node_to_dict(self.root)
        index_path = os.path.join(self.output_dir, "coverage_index.json")

        with open(index_path, "w") as f:
            json.dump(index_data, f, indent=2)


def _normalize_path(project_dir: str, file_path: str) -> str:
    """Normalize a file path to relative path from project_dir"""
    if os.path.isabs(file_path):
        abs_path = file_path
    else:
        # Resolve relative to project_dir first
        candidate = os.path.join(project_dir, file_path)
        if os.path.exists(candidate):
            return file_path
        # Fall back: resolve relative to CWD
        abs_path = os.path.normpath(os.path.abspath(file_path))
    try:
        rel_path = os.path.relpath(abs_path, project_dir)
        # Outside project_dir -> use basename
        if rel_path.startswith(".."):
            rel_path = os.path.basename(abs_path)
    except ValueError:
        rel_path = os.path.basename(abs_path)
    return rel_path

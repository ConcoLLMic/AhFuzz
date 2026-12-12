"""
FuzzerSeed class to manage seed files from fuzzers (like AFL).

This module maintains mappings from seed file names to covered functions/lines, 
and provides queries in the reverse direction.
"""

import os
from collections.abc import Iterable

from loguru import logger


def _is_path_suffix_match(path1: str, path2: str) -> bool:
    """
    Check if one path is a suffix of the other at a directory boundary.

    This avoids false matches like "utils.c" matching "my_utils.c".
    Only matches when the suffix starts after a '/' or is an exact match.

    Examples:
        _is_path_suffix_match("/project/src/utils.c", "src/utils.c") -> True
        _is_path_suffix_match("/project/src/utils.c", "utils.c") -> True
        _is_path_suffix_match("/project/lib/my_utils.c", "utils.c") -> False
        _is_path_suffix_match("bc/bc.c", "/bc-gcov/bc/bc.c") -> True
    """
    if path1 == path2:
        return True

    # Check if path2 is a suffix of path1 at directory boundary
    if len(path1) > len(path2):
        longer, shorter = path1, path2
    else:
        longer, shorter = path2, path1

    if longer.endswith(shorter):
        # Ensure match is at directory boundary
        prefix_len = len(longer) - len(shorter)
        if prefix_len == 0 or longer[prefix_len - 1] == "/":
            return True

    return False


class FuzzerSeedManager:

    def __init__(
        self,
        fuzzer_queue_path: str,
        target_program_exec_cmd: str,
    ) -> None:
        # file_path -> function_name -> set(seed_id)
        self._file_to_functions: dict[str, dict[str, set[str]]] = {}
        # file_path -> line_number -> set(seed_id)
        self._file_to_lines: dict[str, dict[int, set[str]]] = {}  # key: obsolete path
        self.covering_seeds = set()
        self.covered_functions = set()
        self.queue_path = fuzzer_queue_path
        self.target_program_exec_cmd: str = (
            target_program_exec_cmd  # with env vars and 'seed' file placeholder
        )
        # Line number index to avoid adding already tracked lines
        self.added_line_idx = 0

    def add_from_file(self, filepath: str) -> None:
        """
        Read and append coverage mappings from a file like afl-cov/id-delta-cov.
        """
        with open(filepath, encoding="utf-8", errors="replace") as f:
            self.add_from_lines(f)

    def add_from_lines(self, lines: Iterable[str], reset_idx: bool = False) -> None:
        """
        Read and append coverage mappings from an iterable of lines.
        Expected input format per line (comments with '#' are ignored):
            id:NNNNNN,..., CYCLE_INT, /abs/or/rel/path.c, function|line, VALUE

        Examples:
            id:000000,hash:adc8...,        0, /bc-gcov/bc/bc.c, function, yyparse()
            id:000000,src:000000:op:havoc, 0, /bc-gcov/bc/bc.c, line, 1287
        """
        if reset_idx:
            self.added_line_idx = 0

        for i, raw_line in enumerate(lines):

            if i < self.added_line_idx:
                continue  # Skip added lines

            self.added_line_idx = i

            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue

            parsed = self._parse_delta_cov_line(line)
            if parsed is None:
                continue

            seed_id, file_path, cov_type, value = parsed

            # Skip system paths (e.g., /usr/include/*)
            # We used `--disable-lcov-exclude-pattern` in afl-cov to include system paths for faster coverage collection, but now we need to skip them here.
            if os.path.isabs(file_path) and file_path.startswith(
                ("/usr/", "/lib/", "/include/")
            ):
                continue

            if cov_type == "function":
                self._index_function(file_path, value, seed_id)
                self.covered_functions.add(value)
            elif cov_type == "line":
                try:
                    line_no = int(value)
                except ValueError:
                    # Skip unparseable line numbers
                    continue
                self._index_line(file_path, line_no, seed_id)
            else:
                logger.warning(
                    f"Unknown coverage type: {cov_type}, original line: {line}"
                )
                continue

            self.covering_seeds.add(seed_id)

    def get_all_files(self) -> list[str]:
        return list(self._file_to_lines.keys())

    def get_line_coverage_for_file(self, file_path: str) -> dict[int, int]:
        """
        Return {line: number of seeds} for the given file.
        """
        return {
            line: len(seeds)
            for line, seeds in self._file_to_lines.get(file_path, {}).items()
        }

    def get_new_coverage_of_seed(self, seed_id: str) -> dict[str, list[int]]:
        """
        Return the newly covered lines by file {file_path: list of new line numbers} for the given seed.
        """
        new_coverage: dict[str, list[int]] = {}
        for file_path, line_cov_by_seed in self._file_to_lines.items():
            new_lines = []
            for line, seeds in line_cov_by_seed.items():
                if seed_id in seeds:
                    new_lines.append(line)
            if new_lines:
                new_coverage[file_path] = sorted(new_lines)
        return new_coverage

    def get_seed_file_path(self, seed_id: str) -> str | None:
        if seed_id not in self.covering_seeds:
            return None
        return os.path.join(self.queue_path, seed_id)

    def get_exec_command(self) -> str:
        return self.target_program_exec_cmd

    def get_seed_file_content(self, seed_id: str) -> str | bytes:
        seed_file_path = self.get_seed_file_path(seed_id)
        if not seed_file_path:
            raise ValueError(f"Seed {seed_id} not found in {self.queue_path}")
        try:
            # Try to read as text file first
            with open(seed_file_path, encoding="utf-8") as f:
                return f.read()
        except UnicodeDecodeError:
            # Fall back to binary mode for non-text files
            with open(seed_file_path, "rb") as f:
                return f.read()

    def count(self) -> int:
        return len(self.covering_seeds)

    def get_seeds_for_function(self, file_path: str, function_name: str) -> set[str]:
        """
        Return a set of seed IDs that cover the given function in the file.
        Empty set if unknown.
        """
        normalized = self._normalize_function_name(function_name)
        return set(self._file_to_functions.get(file_path, {}).get(normalized, set()))

    def get_seeds_for_line(self, file_path: str, line_number: int) -> set[str]:
        """
        Return a set of seed IDs that cover the given line in the file.
        Empty set if unknown.
        """
        return set(self._file_to_lines.get(file_path, {}).get(line_number, set()))

    def get_one_seed_for_function(
        self, file_path: str, function_name: str
    ) -> str | None:
        """
        Return an arbitrary single seed ID that covers the function, or None if none.
        """
        seeds = self.get_seeds_for_function(file_path, function_name)
        return next(iter(seeds), None)

    def get_one_seed_for_line(self, file_path: str, line_number: int) -> str | None:
        """
        Return an arbitrary single seed ID that covers the line, or None if none.
        """
        seeds = self.get_seeds_for_line(file_path, line_number)
        return next(iter(seeds), None)

    def get_one_seed_for_line_range(
        self, file_path: str, start_line: int, end_line: int
    ) -> tuple[str, set[int]] | None:
        """
        Find the best seed that covers lines within [start_line, end_line].
        Returns the seed with most covered lines in the range.

        Args:
            file_path: Path to the file (can be absolute or relative)
            start_line: Starting line number (inclusive)
            end_line: Ending line number (inclusive)

        Returns:
            Tuple of (seed_id, covered_lines_in_range) if found, None otherwise.
            covered_lines_in_range is a set of line numbers covered within [start_line, end_line].
        """
        if end_line < start_line:
            start_line, end_line = end_line, start_line

        # Try to find the file_map using multiple path variants,
        # since afl-cov output may contain either absolute or relative paths.
        file_map: dict[int, set[str]] = {}
        file_path = os.path.normpath(file_path)

        # First, try direct match
        if file_path in self._file_to_lines:
            file_map = self._file_to_lines[file_path]
        else:
            # Try matching by path suffix with boundary check
            # Ensure match occurs at directory boundary (after '/') to avoid false matches
            # e.g., "utils.c" should NOT match "my_utils.c"
            for stored_path in self._file_to_lines.keys():
                if _is_path_suffix_match(stored_path, file_path):
                    file_map = self._file_to_lines[stored_path]
                    break

        if not file_map:
            return None

        # Get all seeds that cover at least one line in the range
        seeds_coverage: dict[str, set[int]] = {}  # seed_id -> covered_lines_in_range

        for line_num in range(start_line, end_line + 1):
            seed_set = file_map.get(line_num, set())
            for seed_id in seed_set:
                if seed_id not in seeds_coverage:
                    seeds_coverage[seed_id] = set()
                seeds_coverage[seed_id].add(line_num)

        if len(seeds_coverage) == 0:
            return None

        # Find the seed with most covered lines
        best_seed = max(seeds_coverage.items(), key=lambda x: len(x[1]))
        return (best_seed[0], best_seed[1])

    def get_seeds_with_new_coverage(self) -> list[str]:
        """
        Return a set of seed IDs that cover the newly covered lines.
        """
        results = set()
        from app.agents.coverage import Coverage
        from app.agents.trace import TraceCollector

        coverage = Coverage.get_instance()
        for file_path in self._file_to_lines:
            covered_lines = self._file_to_lines[file_path].keys()
            file_coverage: TraceCollector | None = coverage.get_file_coverage(file_path)
            existing_cov_dict: dict[int, int] = (
                file_coverage.get_real_line_coverage()
                if file_coverage is not None
                else {}
            )
            for line_no in covered_lines:
                if existing_cov_dict.get(line_no, 0) == 0:
                    results.add(self.get_one_seed_for_line(file_path, line_no))
        return list(results)

    def _index_function(self, file_path: str, function_name: str, seed_id: str) -> None:
        file_map = self._file_to_functions.setdefault(file_path, {})
        normalized = self._normalize_function_name(function_name)
        seed_set = file_map.setdefault(normalized, set())
        seed_set.add(seed_id)

    def _index_line(self, file_path: str, line_number: int, seed_id: str) -> None:
        file_map = self._file_to_lines.setdefault(file_path, {})
        seed_set = file_map.setdefault(line_number, set())
        seed_set.add(seed_id)

    @staticmethod
    def _parse_delta_cov_line(line: str) -> tuple[str, str, str, str] | None:
        """
        Parse one id-delta-cov line into (seed_id, file_path, cov_type, value)

        Returns None if the line cannot be parsed.
        """
        # Split by commas, but allow spaces around fields
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            return None

        id_field = parts[0]

        # Locate the cycle field: it's the first integer token
        cycle_idx = None
        for i, token in enumerate(parts[1:], start=1):
            if token.isdigit():
                cycle_idx = i
                break
        if cycle_idx is None:
            return None

        # cycle, file path, coverage type, value
        if cycle_idx + 3 >= len(parts):
            return None

        file_path = parts[cycle_idx + 1]
        cov_type = parts[cycle_idx + 2].lower()
        value = parts[cycle_idx + 3]

        if not id_field.startswith("id:"):
            return None

        # Reconstruct the full seed_id
        seed_id = ",".join(parts[:cycle_idx])

        if cov_type not in {"function", "line"}:
            return None

        return seed_id, file_path, cov_type, value

    @staticmethod
    def _normalize_function_name(name: str) -> str:
        # Strip a single trailing "()"
        n = name.strip()
        if n.endswith("()"):
            return n[:-2]
        return n

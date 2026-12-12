import os
import shutil
import tempfile

import pytest

from app.agents.coverage import Coverage, format_line_numbers_compact


class TestFormatLineNumbers:
    """Test line number formatting with smart compression."""

    def test_basic_compression_consecutive(self):
        """Test basic compression of consecutive line numbers."""
        # 5,6,7,8,9 -> "5-9"
        result = format_line_numbers_compact([5, 6, 7, 8, 9])
        assert result == "5-9"

    def test_basic_compression_with_gaps(self):
        """Test basic compression with gaps (no executable info)."""
        # 1,5,6,7,8,9,13 -> "1, 5-9, 13"
        result = format_line_numbers_compact([1, 5, 6, 7, 8, 9, 13])
        assert result == "1, 5-9, 13"

    def test_smart_compression_merge_non_executable(self):
        """Test smart compression: merge when gaps contain only non-executable lines."""
        # 1,5,6,7,8,9,13 with executable={1,5,6,7,8,9,13} -> "1-13"
        # (2-4 and 10-12 are non-executable, so they can be merged)
        executable = {1, 5, 6, 7, 8, 9, 13}
        result = format_line_numbers_compact([1, 5, 6, 7, 8, 9, 13], executable)
        assert result == "1-13"

    def test_smart_compression_blocked_by_executable(self):
        """Test that executable lines in gaps prevent merging."""
        # 1,5,6,7,8,9,20-25 with executable including 15 -> "1-9, 20-25"
        # (15 is executable, so 9 and 20 cannot be merged)
        executable = {1, 5, 6, 7, 8, 9, 15, 20, 21, 22, 23, 24, 25}
        result = format_line_numbers_compact(
            [1, 5, 6, 7, 8, 9, 20, 21, 22, 23, 24, 25], executable
        )
        assert result == "1-9, 20-25"

    def test_single_line(self):
        """Test formatting a single line number."""
        result = format_line_numbers_compact([42])
        assert result == "42"

    def test_two_non_consecutive_lines(self):
        """Test two non-consecutive lines without executable info."""
        result = format_line_numbers_compact([10, 20])
        assert result == "10, 20"

    def test_two_lines_merge_over_non_executable(self):
        """Test merging two lines when gap contains only non-executable lines."""
        # 10, 20 with executable={10, 20} -> "10-20" (11-19 are non-executable)
        executable = {10, 20}
        result = format_line_numbers_compact([10, 20], executable)
        assert result == "10-20"

    def test_empty_list(self):
        """Test empty line number list."""
        result = format_line_numbers_compact([])
        assert result == ""

    def test_unsorted_input(self):
        """Test that unsorted input is handled correctly."""
        result = format_line_numbers_compact([9, 5, 7, 6, 8, 1, 13])
        assert result == "1, 5-9, 13"

    def test_complex_pattern(self):
        """Test complex pattern with multiple ranges and gaps."""
        # 1-3, 10-15, 20-22 with some executable gaps
        lines = [1, 2, 3, 10, 11, 12, 13, 14, 15, 20, 21, 22]
        # Executable at 5 blocks merge between 3 and 10
        # Executable at 18 blocks merge between 15 and 20
        executable = {1, 2, 3, 5, 10, 11, 12, 13, 14, 15, 18, 20, 21, 22}
        result = format_line_numbers_compact(lines, executable)
        assert result == "1-3, 10-15, 20-22"

    def test_chained_compression_over_non_executable(self):
        """Test chained compression when multiple gaps contain non-executable lines.

        Example: 1, 3,4,5, 7,8, 10
        - 2 is executable (blocks 1 and 3 from merging)
        - 6 is NOT executable (allows 5 and 7 to merge)
        - 9 is NOT executable (allows 8 and 10 to merge)
        Result: 1, 3-10 (3-5, 7-8, 10 chain-merge into 3-10)
        """
        executable = {1, 2, 3, 4, 5, 7, 8, 10}  # 6, 9 are NOT executable
        result = format_line_numbers_compact([1, 3, 4, 5, 7, 8, 10], executable)
        assert result == "1, 3-10"

    def test_chained_compression_full_merge(self):
        """Test full chained merge when all gaps contain non-executable lines.

        Example: 1, 5, 10, 15
        - 2,3,4 are NOT executable
        - 6,7,8,9 are NOT executable
        - 11,12,13,14 are NOT executable
        Result: 1-15 (all chain-merge)
        """
        executable = {1, 5, 10, 15}  # All gaps are non-executable
        result = format_line_numbers_compact([1, 5, 10, 15], executable)
        assert result == "1-15"

    def test_chained_compression_middle_blocked(self):
        """Test chained merge blocked in the middle.

        Example: 1, 3, 5, 7, 9
        - 2 is NOT executable (1-3 can merge)
        - 4 IS executable (blocks 3-5)
        - 6 is NOT executable (5-7 can merge)
        - 8 is NOT executable (7-9 can merge, chain with 5-7)
        Result: 1-3, 5-9
        """
        executable = {1, 3, 4, 5, 7, 9}  # 2, 6, 8 are NOT executable; 4 IS executable
        result = format_line_numbers_compact([1, 3, 5, 7, 9], executable)
        assert result == "1-3, 5-9"

    # === Last Range Corner Cases ===

    def test_last_range_single_element(self):
        """Test last range is a single isolated element."""
        # 1-3, 10 -> last range is single element "10"
        result = format_line_numbers_compact([1, 2, 3, 10])
        assert result == "1-3, 10"

    def test_last_range_is_consecutive_range(self):
        """Test last range is a consecutive range (start != prev)."""
        # 1, 10-15 -> last range is "10-15"
        result = format_line_numbers_compact([1, 10, 11, 12, 13, 14, 15])
        assert result == "1, 10-15"

    def test_last_range_two_consecutive_elements(self):
        """Test last range is exactly two consecutive elements."""
        # 1, 10, 11 -> last range is "10-11"
        result = format_line_numbers_compact([1, 10, 11])
        assert result == "1, 10-11"

    def test_last_range_smart_merge_single_to_range(self):
        """Test last single element merges with prev via smart compression.

        Example: 1, 5, 10 with executable={1, 5, 10}
        - 2,3,4 are NOT executable (allows 1-5 merge)
        - 6,7,8,9 are NOT executable (allows 5-10 merge)
        Result: 1-10 (chained)
        """
        executable = {1, 5, 10}
        result = format_line_numbers_compact([1, 5, 10], executable)
        assert result == "1-10"

    def test_last_range_smart_merge_blocked(self):
        """Test last element cannot merge due to executable line in gap.

        Example: 1-3, 10 with executable including 7
        - 7 is executable, blocks 3-10 merge
        Result: 1-3, 10
        """
        executable = {1, 2, 3, 7, 10}
        result = format_line_numbers_compact([1, 2, 3, 10], executable)
        assert result == "1-3, 10"

    def test_last_range_is_only_element_after_range(self):
        """Test when only a range followed by single last element."""
        # 5-9, 20 -> last is isolated "20"
        result = format_line_numbers_compact([5, 6, 7, 8, 9, 20])
        assert result == "5-9, 20"

    def test_two_elements_form_last_range(self):
        """Test input of exactly two consecutive elements (entire list is last range)."""
        result = format_line_numbers_compact([10, 11])
        assert result == "10-11"

    def test_two_elements_non_consecutive_last_range(self):
        """Test input of exactly two non-consecutive elements."""
        result = format_line_numbers_compact([10, 20])
        assert result == "10, 20"

    def test_last_range_smart_merge_two_elements(self):
        """Test two non-consecutive elements merge via smart compression.

        10, 20 with executable={10, 20} -> "10-20"
        """
        executable = {10, 20}
        result = format_line_numbers_compact([10, 20], executable)
        assert result == "10-20"

    def test_all_elements_form_single_range(self):
        """Test when all elements form a single consecutive range (no separate last range handling)."""
        result = format_line_numbers_compact([1, 2, 3, 4, 5])
        assert result == "1-5"

    def test_last_range_ends_with_large_gap(self):
        """Test last range after a large gap."""
        # 1, 100 -> gap of 98 lines, no smart merge without executable info
        result = format_line_numbers_compact([1, 100])
        assert result == "1, 100"

        # With smart merge: all gaps are non-executable
        executable = {1, 100}
        result = format_line_numbers_compact([1, 100], executable)
        assert result == "1-100"


class TestCoverage:
    @pytest.fixture
    def temp_dir(self):
        """Create a temporary directory for test files."""
        temp_dir = tempfile.mkdtemp()
        yield temp_dir
        shutil.rmtree(temp_dir)

    @pytest.fixture
    def sample_file_path(self, temp_dir):
        """Create a sample file for testing."""
        file_path = os.path.join(temp_dir, "test_file.py")
        with open(file_path, "w") as f:
            f.write(
                "import sys\n\ndef test_function():\n    sys.stderr.write('enter test_function 1')\n    print('Hello, World!')\n    sys.stderr.write('exit test_function 1')\n"
            )
        return file_path

    @pytest.fixture
    def coverage_instance(self, sample_file_path):
        """Get a coverage instance with some data."""
        # Reset singleton instance for tests
        Coverage._instance = None

        # Get a fresh instance
        coverage = Coverage.get_instance()

        # Generate a sample trace
        sample_trace = "enter test_function 1\nexit test_function 1\n"

        # Collect trace information
        (
            new_covered_lines,
            new_line_numbers,
            is_target_lines_covered,
            execution_summary,
        ) = coverage.collect_trace(sample_file_path, sample_trace, target_lines=(4, 4))
        assert new_covered_lines == 1, "New covered lines should be 1"
        assert len(new_line_numbers) == 1, "Should have 1 new line number"
        assert is_target_lines_covered, "Target lines should be covered"
        assert execution_summary.__contains__(
            "import sys\n\ndef test_function():\n    print('Hello, World!')\n"
        ), "Execution summary should be correct"

        return coverage

    def test_save_and_load(self, temp_dir, coverage_instance, sample_file_path):
        """Test saving and loading coverage data."""
        # Define save path
        save_path = os.path.join(temp_dir, "coverage_data.dill")

        # Save coverage data
        success = coverage_instance.save_to_file(
            save_path, async_save=False
        )  # sync save
        assert success, "Failed to save coverage data"
        assert os.path.exists(save_path), "Save file was not created"

        # Get a list of files and other data before loading
        original_files = coverage_instance.get_all_files()
        original_has_coverage = coverage_instance.has_coverage_for(sample_file_path)

        # Reset singleton instance to simulate application restart
        Coverage._instance = None

        # Load coverage data
        loaded_coverage = Coverage.load_from_file(save_path)

        # Check if the loaded instance is properly set as singleton
        assert Coverage.get_instance() is loaded_coverage

        # Verify loaded data
        loaded_files = loaded_coverage.get_all_files()
        loaded_has_coverage = loaded_coverage.has_coverage_for(sample_file_path)

        # Assert data integrity
        assert loaded_files == original_files, "Files list doesn't match after loading"
        assert (
            loaded_has_coverage == original_has_coverage
        ), "Coverage status doesn't match after loading"

        # Get trace collectors and verify they are properly loaded
        original_tc = coverage_instance.get_file_coverage(sample_file_path)
        loaded_tc = loaded_coverage.get_file_coverage(sample_file_path)

        # Verify TraceCollector objects
        assert loaded_tc is not None, "TraceCollector not loaded properly"
        assert (
            loaded_tc.file_path == original_tc.file_path
        ), "TraceCollector file_path doesn't match"
        assert (
            loaded_tc.language == original_tc.language
        ), "TraceCollector language doesn't match"

        # Verify internal data structures
        assert loaded_tc.line2code, "TraceCollector line2code is empty"
        assert loaded_tc.block2cov, "TraceCollector block2cov is empty"
        assert (
            loaded_tc.line2code == original_tc.line2code
        ), "TraceCollector line2code doesn't match"

    def test_async_save(self, temp_dir, coverage_instance):
        """Test asynchronous save functionality."""
        save_path = os.path.join(temp_dir, "coverage_async.dill")

        # Start async save
        success = coverage_instance.save_to_file(save_path, async_save=True)
        assert success, "Failed to start async save"

        # Wait for save process to complete
        if Coverage._save_process is not None:
            Coverage._save_process.join()

        # Verify file exists after save process completes
        assert os.path.exists(save_path), "Save file was not created after async save"

    def test_error_handling(self, temp_dir):
        """Test error handling during save and load."""
        # Initialize coverage
        Coverage._instance = None
        coverage = Coverage.get_instance()

        # Try to save to invalid location with sync save
        invalid_path = os.path.join(temp_dir, "non_existent_dir", "coverage.dill")
        success = coverage.save_to_file(invalid_path, async_save=False)
        assert not success, "Save to invalid location should fail with sync save"

        # Try async save to invalid location
        success = coverage.save_to_file(invalid_path, async_save=True)
        assert success, "Async save should return success immediately"

        # Wait for save process to complete
        if Coverage._save_process is not None:
            Coverage._save_process.join()

        # Verify file doesn't exist after failed async save
        assert not os.path.exists(
            invalid_path
        ), "File should not exist after failed async save"

        # Try to load from non-existent file
        non_existent_file = os.path.join(temp_dir, "non_existent.dill")
        loaded = Coverage.load_from_file(non_existent_file)
        assert (
            loaded is Coverage.get_instance()
        ), "Should return default instance on load failure"

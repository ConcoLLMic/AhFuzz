"""
Integration tests for coverage report generation.
Tests the complete workflow from coverage collection to HTML report generation.
"""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from app.agents.coverage import Coverage


class TestCoverageReportIntegration:
    """Integration tests for complete coverage reporting workflow."""

    @pytest.fixture
    def temp_project_dir(self):
        """Create a temporary project directory with sample code."""
        temp_dir = tempfile.mkdtemp(prefix="coverage_test_")
        project_dir = Path(temp_dir) / "test_project"
        project_dir.mkdir()

        # Create src directory with sample C files
        src_dir = project_dir / "src"
        src_dir.mkdir()

        main_c = src_dir / "main.c"
        main_c.write_text(
            """#include <stdio.h>
#include "utils.h"

int main(int argc, char *argv[]) {
    printf("Hello, Coverage!\\n");
    
    int result = add(5, 3);
    printf("5 + 3 = %d\\n", result);
    
    if (argc > 1) {
        printf("Argument: %s\\n", argv[1]);
    }
    
    return 0;
}
"""
        )

        utils_h = src_dir / "utils.h"
        utils_h.write_text(
            """#ifndef UTILS_H
#define UTILS_H

int add(int a, int b);
int multiply(int a, int b);

#endif
"""
        )

        utils_c = src_dir / "utils.c"
        utils_c.write_text(
            """#include "utils.h"

int add(int a, int b) {
    return a + b;
}

int multiply(int a, int b) {
    int result = 0;
    for (int i = 0; i < b; i++) {
        result += a;
    }
    return result;
}
"""
        )

        # Create tests directory
        tests_dir = project_dir / "tests"
        tests_dir.mkdir()

        test_c = tests_dir / "test_utils.c"
        test_c.write_text(
            """#include <assert.h>
#include "../src/utils.h"

void test_add() {
    assert(add(2, 3) == 5);
    assert(add(-1, 1) == 0);
}

void test_multiply() {
    assert(multiply(3, 4) == 12);
    assert(multiply(0, 5) == 0);
}

int main() {
    test_add();
    test_multiply();
    return 0;
}
"""
        )

        yield project_dir

        # Cleanup
        shutil.rmtree(temp_dir)

    @pytest.fixture
    def coverage_with_data(self, temp_project_dir):
        """Create a coverage instance with simulated coverage data."""
        # Reset singleton for test isolation
        Coverage._instance = None

        coverage = Coverage.get_instance(
            external_instr=True,
            project_dir=str(temp_project_dir),
            output_dir=str(temp_project_dir / "coverage_report"),
        )

        # Simulate coverage for main.c (partial coverage)
        main_c = str(temp_project_dir / "src" / "main.c")
        tc_main = coverage.get_file_coverage(main_c)
        if tc_main:
            tc_main.line2code = {
                1: "#include <stdio.h>",
                2: '#include "utils.h"',
                3: "",
                4: "int main(int argc, char *argv[]) {",
                5: '    printf("Hello, Coverage!\\n");',
                6: "    ",
                7: "    int result = add(5, 3);",
                8: '    printf("5 + 3 = %d\\n", result);',
                9: "    ",
                10: "    if (argc > 1) {",
                11: '        printf("Argument: %s\\n", argv[1]);',
                12: "    }",
                13: "    ",
                14: "    return 0;",
                15: "}",
            }
            tc_main.external_instr = True
            tc_main.size = len(tc_main.line2code)
            tc_main.real_line2cov = {i: 0 for i in range(1, tc_main.size + 1)}
            tc_main.real_line2line = {i: i for i in range(1, tc_main.size + 1)}

            # Mark covered lines (lines 10-12 not covered)
            for line in [1, 2, 4, 5, 6, 7, 8, 9, 14]:
                tc_main.real_line2cov[line] = 1

        # Simulate coverage for utils.c (good coverage)
        utils_c = str(temp_project_dir / "src" / "utils.c")
        tc_utils = coverage.get_file_coverage(utils_c)
        if tc_utils:
            tc_utils.line2code = {
                1: '#include "utils.h"',
                2: "",
                3: "int add(int a, int b) {",
                4: "    return a + b;",
                5: "}",
                6: "",
                7: "int multiply(int a, int b) {",
                8: "    int result = 0;",
                9: "    for (int i = 0; i < b; i++) {",
                10: "        result += a;",
                11: "    }",
                12: "    return result;",
                13: "}",
            }
            tc_utils.external_instr = True
            tc_utils.size = len(tc_utils.line2code)
            tc_utils.real_line2cov = {i: 0 for i in range(1, tc_utils.size + 1)}
            tc_utils.real_line2line = {i: i for i in range(1, tc_utils.size + 1)}

            # Mark all executable lines as covered
            for line in [1, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13]:
                tc_utils.real_line2cov[line] = 1

        # Simulate coverage for test_utils.c (full coverage)
        test_c = str(temp_project_dir / "tests" / "test_utils.c")
        tc_test = coverage.get_file_coverage(test_c)
        if tc_test:
            tc_test.line2code = {
                1: "#include <assert.h>",
                2: '#include "../src/utils.h"',
                3: "",
                4: "void test_add() {",
                5: "    assert(add(2, 3) == 5);",
                6: "    assert(add(-1, 1) == 0);",
                7: "}",
                8: "",
                9: "void test_multiply() {",
                10: "    assert(multiply(3, 4) == 12);",
                11: "    assert(multiply(0, 5) == 0);",
                12: "}",
                13: "",
                14: "int main() {",
                15: "    test_add();",
                16: "    test_multiply();",
                17: "    return 0;",
                18: "}",
            }
            tc_test.external_instr = True
            tc_test.size = len(tc_test.line2code)
            tc_test.real_line2cov = {i: 0 for i in range(1, tc_test.size + 1)}
            tc_test.real_line2line = {i: i for i in range(1, tc_test.size + 1)}

            # Mark all executable lines as covered
            for line in [1, 2, 4, 5, 6, 7, 9, 10, 11, 12, 14, 15, 16, 17]:
                tc_test.real_line2cov[line] = 1

        return coverage

    def test_complete_workflow(self, temp_project_dir, coverage_with_data):
        """Test the complete workflow: setup -> collect -> report -> verify."""
        coverage = coverage_with_data

        # Report directory is auto-set to <output_dir>/coverage
        report_dir = temp_project_dir / "coverage_report" / "coverage"

        # Verify coverage data was collected
        assert len(coverage.file2cov) == 3, "Should have 3 files with coverage"

        # Verify coverage statistics
        for file_path, tc in coverage.file2cov.items():
            cov_dict = tc.get_real_line_coverage()
            covered = sum(1 for c in cov_dict.values() if c > 0)
            total = len(cov_dict)
            assert covered > 0, f"File {file_path} should have some coverage"
            assert total > 0, f"File {file_path} should have some lines"

        # Generate report
        index_path = coverage.generate_coverage_report()

        # Verify report was generated
        assert index_path is not None, "Report generation should succeed"
        assert os.path.exists(index_path), "Index HTML should exist"
        assert os.path.exists(
            os.path.join(report_dir, "coverage_index.json")
        ), "JSON index should exist"

    def test_report_content(self, temp_project_dir, coverage_with_data):
        """Test that generated HTML contains expected content."""
        coverage = coverage_with_data
        index_path = coverage.generate_coverage_report()

        # Read and verify index.html content
        with open(index_path) as f:
            html_content = f.read()

        # Check for key elements in succinct format
        assert "Coverage:" in html_content
        assert "src" in html_content or "tests" in html_content
        assert "lines" in html_content.lower()
        assert "<!DOCTYPE html>" in html_content
        assert "[DIR]" in html_content or "[FILE]" in html_content

    def test_coverage_statistics(self, temp_project_dir, coverage_with_data):
        """Test that coverage statistics are calculated correctly."""
        coverage = coverage_with_data

        # Check main.c statistics (partial coverage)
        main_c = str(temp_project_dir / "src" / "main.c")
        tc_main = coverage.get_file_coverage(main_c)
        assert tc_main is not None

        cov_dict = tc_main.get_real_line_coverage()
        covered = sum(1 for c in cov_dict.values() if c > 0)
        total = len(cov_dict)
        coverage_pct = (covered / total * 100) if total > 0 else 0

        assert covered == 9, f"Expected 9 covered lines in main.c, got {covered}"
        assert total == 15, f"Expected 15 total lines in main.c, got {total}"
        assert coverage_pct == pytest.approx(60.0, rel=0.1)

        # Check utils.c statistics (good coverage)
        utils_c = str(temp_project_dir / "src" / "utils.c")
        tc_utils = coverage.get_file_coverage(utils_c)
        assert tc_utils is not None

        cov_dict_utils = tc_utils.get_real_line_coverage()
        covered_utils = sum(1 for c in cov_dict_utils.values() if c > 0)
        total_utils = len(cov_dict_utils)
        coverage_pct_utils = (
            (covered_utils / total_utils * 100) if total_utils > 0 else 0
        )

        assert covered_utils == 11
        assert total_utils == 13
        assert coverage_pct_utils == pytest.approx(84.6, rel=0.1)

    def test_report_with_no_coverage(self, temp_project_dir):
        """Test report generation with empty coverage data."""
        Coverage._instance = None
        coverage = Coverage.get_instance(
            external_instr=True,
            project_dir=str(temp_project_dir),
            output_dir=str(temp_project_dir / "coverage_report"),
        )

        report_dir = temp_project_dir / "coverage_report" / "coverage"

        # Generate report with no coverage data
        index_path = coverage.generate_coverage_report()

        # Should still generate basic structure
        if index_path:
            assert os.path.exists(index_path)
            assert os.path.exists(report_dir / "coverage_index.json")

    def test_multiple_subdirectories(self, temp_project_dir, coverage_with_data):
        """Test that structure handles multiple subdirectories."""
        coverage = coverage_with_data
        report_dir = temp_project_dir / "coverage_report" / "coverage"

        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        # Check that subdirectory HTML files are created
        # Should have index for root and potentially for subdirectories
        html_files = list(report_dir.glob("*.html"))
        assert len(html_files) > 0, "Should have at least one HTML file"

    def test_file_annotation(self, temp_project_dir, coverage_with_data):
        """Test that individual file pages show line-by-line coverage."""
        coverage = coverage_with_data
        report_dir = temp_project_dir / "coverage_report" / "coverage"

        coverage.generate_coverage_report()

        # Find a file-specific HTML page (not index, not directories)
        file_htmls = [
            f
            for f in report_dir.glob("*.html")
            if f.name != "index.html" and not f.name.endswith("_index.html")
        ]

        if file_htmls:
            with open(file_htmls[0]) as f:
                content = f.read()

            # Should contain line numbers and coverage markers in succinct format
            assert (
                "Line |" in content or "Coverage" in content
            ), f"File HTML should contain line-by-line coverage. Found file: {file_htmls[0].name}"
            assert (
                "COV" in content or "UNCOV" in content or "File:" in content
            ), "Should show coverage status for lines"

    def test_coverage_summary_filtered(self, temp_project_dir, coverage_with_data):
        """Test that get_coverage_summary correctly filters by changed files."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        # Get all files being tracked
        all_files = coverage.get_all_files()
        assert len(all_files) > 0

        # Test 1: Get summary for specific changed files (dict: file -> list of new line numbers)
        changed_files = {
            all_files[0]: [1, 2, 3, 4, 5]
        }  # Just one file with 5 new lines
        summary = coverage.get_coverage_summary(changed_files)

        assert summary, "Summary should not be empty"
        assert "Coverage" in summary, "Should contain coverage info"
        assert "Updated Coverage" in summary, "Should indicate updated coverage section"

        # The changed file should be mentioned (check basename)
        changed_file_basename = os.path.basename(all_files[0])
        assert (
            changed_file_basename in summary or all_files[0] in summary
        ), f"Summary should mention the changed file: {all_files[0]}"

        # Test 2: Get summary without filter (overall coverage)
        overall_summary = coverage.get_coverage_summary(None)
        assert overall_summary, "Overall summary should not be empty"
        assert "Overall Coverage" in overall_summary, "Should show overall coverage"

        # Test 3: Get summary with no matching files
        non_existent_files = {"/tmp/nonexistent/file.c": []}
        empty_summary = coverage.get_coverage_summary(non_existent_files)
        # Should still return a summary, but indicate no changes
        assert empty_summary == "", "Summary should be empty"

    def test_coverage_summary_diff_format(self, temp_project_dir, coverage_with_data):
        """Test that coverage summary shows diff trends correctly."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        all_files = coverage.get_all_files()
        assert len(all_files) >= 2, "Need at least 2 files for this test"

        # Test with multiple files having different new line counts
        changed_files = {
            all_files[0]: [1, 2, 3],  # 3 new lines
            all_files[1]: [10, 11, 12, 13, 14],  # 5 new lines
        }
        summary = coverage.get_coverage_summary(changed_files)

        # Check diff format: (+new) covered/total (old%→new%)
        assert "(+" in summary, "Should show new lines indicator (+N)"
        assert "→" in summary, "Should show percentage change arrow"
        assert "%" in summary, "Should show percentage"

        # Check format header (updated format)
        assert "Format:" in summary, "Should have format explanation"
        assert "covered/total" in summary, "Should have format explanation in header"

        # Check compressed line numbers are shown
        # [1, 2, 3] -> "1-3", [10, 11, 12, 13, 14] -> "10-14"
        assert (
            "1-3" in summary
        ), f"Should show compressed line numbers 1-3. Summary:\n{summary}"
        assert (
            "10-14" in summary
        ), f"Should show compressed line numbers 10-14. Summary:\n{summary}"

    def test_coverage_summary_directory_suffix(
        self, temp_project_dir, coverage_with_data
    ):
        """Test that directories have trailing slash in coverage summary."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        all_files = coverage.get_all_files()
        changed_files = {all_files[0]: [1, 2]}
        summary = coverage.get_coverage_summary(changed_files)

        # Directories should have trailing slash (src/, tests/, etc.)
        # Check that at least one directory with slash exists in output
        assert "/" in summary, "Should have directory with trailing slash"
        # The tree structure uses "├──" for items
        assert "├──" in summary or "│" in summary, "Should have tree structure"

    def test_coverage_summary_overall_shows_children(
        self, temp_project_dir, coverage_with_data
    ):
        """Test that Overall Coverage section shows first-level children."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        # Get overall summary (no filter)
        summary = coverage.get_coverage_summary(None)

        # Should show Overall Coverage header
        assert "## Accumulated Overall Coverage" in summary

        # Should show first-level directories with their coverage
        # The test project has src/ and tests/ directories
        lines = summary.split("\n")
        child_lines = [line for line in lines if line.strip().startswith("- ")]
        assert (
            len(child_lines) > 0
        ), "Should show first-level children under Overall Coverage"

        # Each child line should have coverage info
        for line in child_lines:
            assert "/" in line, f"Child line should have coverage fraction: {line}"
            assert "%" in line, f"Child line should have percentage: {line}"

    def test_coverage_summary_directory_diff_accumulation(
        self, temp_project_dir, coverage_with_data
    ):
        """Test that directory diff correctly accumulates from child files."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        all_files = coverage.get_all_files()
        # Find files in same directory (src/)
        src_files = [f for f in all_files if "/src/" in f]

        if len(src_files) >= 2:
            # Two files with known diff values (list of line numbers)
            changed_files = {
                src_files[0]: [1, 2, 3],  # 3 new lines
                src_files[1]: [10, 11, 12, 13, 14, 15, 16],  # 7 new lines
            }
            summary = coverage.get_coverage_summary(changed_files)

            # The parent directory should show accumulated diff (+10)
            # Check that we have a line with (+10) for the parent
            assert "(+10)" in summary, (
                f"Parent directory should show accumulated diff (+10). "
                f"Summary:\n{summary}"
            )

    def test_coverage_summary_multilevel_diff_accumulation(self, coverage_with_data):
        """
        End-to-end test: verify diff accumulation across multiple directory levels.

        Test structure:
            test_project/
            ├── src/
            │   ├── main.c (+3)
            │   └── utils.c (+5)
            └── tests/
                └── test_utils.c (+2)

        Expected accumulation:
            - main.c: +3
            - utils.c: +5
            - src/: +8 (3+5)
            - test_utils.c: +2
            - tests/: +2
            - root (test_project/): +10 (8+2)
        """
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        all_files = coverage.get_all_files()

        # Identify files by their paths
        main_c = next((f for f in all_files if "main.c" in f), None)
        utils_c = next((f for f in all_files if "utils.c" in f), None)
        test_utils_c = next((f for f in all_files if "test_utils.c" in f), None)

        assert main_c is not None, "main.c should exist"
        assert utils_c is not None, "utils.c should exist"
        assert test_utils_c is not None, "test_utils.c should exist"

        # Set known diff values for each file (list of line numbers)
        changed_files = {
            main_c: [1, 2, 3],  # src/main.c: +3
            utils_c: [10, 11, 12, 13, 14],  # src/utils.c: +5
            test_utils_c: [20, 21],  # tests/test_utils.c: +2
        }
        summary = coverage.get_coverage_summary(changed_files)

        # Parse the summary to verify each level's accumulation
        lines = summary.split("\n")

        # Helper to find diff value in a line
        def extract_diff(line: str) -> int | None:
            """Extract diff value from line like '(+8) 10/20 (50%→80%)'"""
            import re

            match = re.search(r"\(\+(\d+)\)", line)
            return int(match.group(1)) if match else None

        # Find lines for each node and verify their diffs
        file_diffs = {}
        dir_diffs = {}

        for line in lines:
            diff = extract_diff(line)
            if diff is not None:
                # Use exact matching to avoid "utils.c" matching "test_utils.c"
                if "test_utils.c" in line:
                    file_diffs["test_utils.c"] = diff
                elif "utils.c" in line:  # Only matches if "test_utils.c" didn't match
                    file_diffs["utils.c"] = diff
                elif "main.c" in line:
                    file_diffs["main.c"] = diff
                elif (
                    "tests/" in line
                ):  # Check tests/ before src/ to avoid substring issues
                    dir_diffs["tests/"] = diff
                elif "src/" in line:
                    dir_diffs["src/"] = diff
                # Root directory (first line without tree prefix but with directory name)
                elif not line.startswith(("├", "│")) and "/" in line and "(+" in line:
                    dir_diffs["root"] = diff

        # Verify file-level diffs
        assert (
            file_diffs.get("main.c") == 3
        ), f"main.c should have diff +3, got {file_diffs.get('main.c')}. Summary:\n{summary}"
        assert (
            file_diffs.get("utils.c") == 5
        ), f"utils.c should have diff +5, got {file_diffs.get('utils.c')}. Summary:\n{summary}"
        assert (
            file_diffs.get("test_utils.c") == 2
        ), f"test_utils.c should have diff +2, got {file_diffs.get('test_utils.c')}. Summary:\n{summary}"

        # Verify directory-level accumulation
        assert (
            dir_diffs.get("src/") == 8
        ), f"src/ should have accumulated diff +8 (3+5), got {dir_diffs.get('src/')}. Summary:\n{summary}"
        assert (
            dir_diffs.get("tests/") == 2
        ), f"tests/ should have accumulated diff +2, got {dir_diffs.get('tests/')}. Summary:\n{summary}"

        # Verify root-level accumulation (total of all files)
        assert (
            dir_diffs.get("root") == 10
        ), f"Root should have accumulated diff +10 (8+2), got {dir_diffs.get('root')}. Summary:\n{summary}"

        # Verify compressed line numbers are shown for file nodes
        # main_c: [1, 2, 3] -> "1-3"
        # utils_c: [10, 11, 12, 13, 14] -> "10-14"
        # test_utils_c: [20, 21] -> "20-21"
        assert (
            "1-3" in summary
        ), f"main.c should show compressed line numbers 1-3. Summary:\n{summary}"
        assert (
            "10-14" in summary
        ), f"utils.c should show compressed line numbers 10-14. Summary:\n{summary}"
        assert (
            "20-21" in summary
        ), f"test_utils.c should show compressed line numbers 20-21. Summary:\n{summary}"

        # Print summary for debugging if needed
        print(f"\n=== Coverage Summary ===\n{summary}")
        print(f"\nFile diffs: {file_diffs}")
        print(f"Dir diffs: {dir_diffs}")

    def test_coverage_summary_shows_compressed_line_numbers(
        self, temp_project_dir, coverage_with_data
    ):
        """Test that coverage summary shows compressed line numbers for file nodes."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        all_files = coverage.get_all_files()
        assert len(all_files) > 0

        # Use consecutive line numbers that should be compressed (1,2,3,4,5 -> 1-5)
        # and non-consecutive that should stay separate (10, 15)
        changed_files = {all_files[0]: [1, 2, 3, 4, 5, 10, 15]}
        summary = coverage.get_coverage_summary(changed_files)

        # Should show compressed line numbers in file nodes
        # Format: filename: (+N) covered/total (old%→new%): line_numbers
        assert (
            "1-5" in summary
        ), f"Should show compressed range 1-5. Summary:\n{summary}"

        # Should have format explanation
        assert "Format:" in summary, "Should have format explanation"
        assert (
            "compressed" in summary
        ), "Should mention compression in format explanation"

    def test_coverage_summary_format_explanation(
        self, temp_project_dir, coverage_with_data
    ):
        """Test that coverage summary includes proper format explanation."""
        coverage = coverage_with_data

        # Generate report first
        index_path = coverage.generate_coverage_report()
        assert index_path is not None

        all_files = coverage.get_all_files()
        changed_files = {all_files[0]: [1, 2, 3]}
        summary = coverage.get_coverage_summary(changed_files)

        # Check format explanation line
        assert "### Updated Coverage" in summary, "Should have Updated Coverage header"
        assert "Format:" in summary, "Should have format explanation"
        assert (
            "'[new line numbers]' are only shown in file nodes" in summary
        ), "Should explain that file nodes have line numbers"
        assert "[1,2,3]→[1-3]" in summary, "Should show compression example"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
    shutil.rmtree("coverage", ignore_errors=True)

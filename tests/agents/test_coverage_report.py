"""
Tests for coverage report generation.
"""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from app.agents.coverage import Coverage, CoverageNode, CoverageReport, CoverageStats


class MockTraceCollector:
    """Mock TraceCollector for testing coverage reports."""

    def __init__(self, coverage_data, content_data, begin_copyright_lines=0):
        """
        Initialize mock trace collector.

        Args:
            coverage_data: Dict mapping line numbers to coverage counts
            content_data: Dict mapping line numbers to source code lines
            begin_copyright_lines: Number of copyright lines at start of file (default: 0)
        """
        self.instrumentation_cnt = 0
        self.begin_copyright_lines = begin_copyright_lines
        self._coverage = coverage_data
        self._content = content_data
        self.real_line2line = {line_no: line_no for line_no in content_data.keys()}
        # All lines with coverage data are considered executable for testing
        self._executable_real_lines = set(coverage_data.keys())

    def get_real_line_coverage(self):
        return self._coverage

    @property
    def line2code(self):
        return self._content


class TestCoverageStats:
    """Test CoverageStats dataclass."""

    def test_coverage_percent_calculation(self):
        stats = CoverageStats(lines_covered=75, lines_total=100)
        assert stats.coverage_percent == 75.0

    def test_coverage_percent_zero_total(self):
        stats = CoverageStats(lines_covered=0, lines_total=0)
        assert stats.coverage_percent == 0.0

    def test_stats_addition(self):
        stats1 = CoverageStats(lines_covered=50, lines_total=100)
        stats2 = CoverageStats(lines_covered=30, lines_total=50)
        combined = stats1 + stats2
        assert combined.lines_covered == 80
        assert combined.lines_total == 150
        assert combined.coverage_percent == pytest.approx(53.33, rel=0.01)


class TestCoverageNode:
    """Test CoverageNode functionality."""

    def test_node_creation(self):
        node = CoverageNode(name="test", path="/test", is_file=False)
        assert node.name == "test"
        assert node.path == "/test"
        assert not node.is_file
        assert len(node.children) == 0

    def test_add_child(self):
        parent = CoverageNode(name="parent", path="/parent", is_file=False)
        child = CoverageNode(name="child", path="/parent/child", is_file=True)
        parent.add_child(child)
        assert "child" in parent.children
        assert parent.children["child"] == child
        assert child.parent == parent

    def test_get_or_create_child(self):
        parent = CoverageNode(name="parent", path="/parent", is_file=False)
        child = parent.get_or_create_child("child", is_file=True)
        assert "child" in parent.children
        assert child.name == "child"
        assert child.path == "/parent/child"
        assert child.is_file

        # Get existing child
        same_child = parent.get_or_create_child("child", is_file=True)
        assert same_child == child

    def test_update_stats_recursive(self):
        root = CoverageNode(name="root", path="/root", is_file=False)

        # Add file children with stats
        file1 = CoverageNode(
            name="file1.c",
            path="/root/file1.c",
            is_file=True,
            stats=CoverageStats(lines_covered=50, lines_total=100),
        )
        file2 = CoverageNode(
            name="file2.c",
            path="/root/file2.c",
            is_file=True,
            stats=CoverageStats(lines_covered=30, lines_total=50),
        )

        root.add_child(file1)
        root.add_child(file2)

        # Update stats
        root.update_stats_recursive()

        assert root.stats.lines_covered == 80
        assert root.stats.lines_total == 150
        assert root.stats.coverage_percent == pytest.approx(53.33, rel=0.01)

    def test_get_sorted_children(self):
        root = CoverageNode(name="root", path="/root", is_file=False)

        # Add mixed children
        dir1 = CoverageNode(name="zdir", path="/root/zdir", is_file=False)
        dir2 = CoverageNode(name="adir", path="/root/adir", is_file=False)
        file1 = CoverageNode(
            name="file1.c",
            path="/root/file1.c",
            is_file=True,
            stats=CoverageStats(lines_covered=90, lines_total=100),  # 90%
        )
        file2 = CoverageNode(
            name="file2.c",
            path="/root/file2.c",
            is_file=True,
            stats=CoverageStats(lines_covered=30, lines_total=100),  # 30%
        )

        root.add_child(file1)
        root.add_child(dir1)
        root.add_child(file2)
        root.add_child(dir2)

        sorted_children = root.get_sorted_children()

        # Directories should come first, sorted by name
        assert sorted_children[0] == dir2  # adir
        assert sorted_children[1] == dir1  # zdir
        # Files should come next, sorted by coverage (ascending)
        assert sorted_children[2] == file2  # 30%
        assert sorted_children[3] == file1  # 90%


class TestCoverageReport:
    """Test coverage report generation."""

    @pytest.fixture
    def temp_project_dir(self):
        """Create a temporary project directory with sample files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = Path(tmpdir) / "project"
            project_dir.mkdir()

            # Create sample source files
            src_dir = project_dir / "src"
            src_dir.mkdir()

            file1 = src_dir / "main.c"
            file1.write_text(
                """#include <stdio.h>

int main() {
    printf("Hello, world!\\n");
    return 0;
}
"""
            )

            file2 = src_dir / "utils.c"
            file2.write_text(
                """#include <stdio.h>

int add(int a, int b) {
    return a + b;
}

int sub(int a, int b) {
    return a - b;
}
"""
            )

            yield project_dir

    @pytest.fixture
    def temp_output_dir(self):
        """Create a temporary output directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield tmpdir

    def test_report_creation(self, temp_project_dir, temp_output_dir):
        """Test basic report creation."""
        report = CoverageReport(str(temp_project_dir), temp_output_dir)
        assert report.project_dir == str(temp_project_dir)
        assert report.output_dir == temp_output_dir
        assert report.root.name == temp_project_dir.name

    def test_html_generation(self, temp_project_dir, temp_output_dir):
        """Test HTML generation."""
        report = CoverageReport(str(temp_project_dir), temp_output_dir)

        # Create mock coverage data
        file1_path = str(temp_project_dir / "src" / "main.c")
        mock_file2cov = {
            file1_path: MockTraceCollector(
                coverage_data={1: 0, 2: 1, 3: 1, 4: 1, 5: 1, 6: 0},
                content_data={
                    1: "#include <stdio.h>",
                    2: "",
                    3: "int main() {",
                    4: '    printf("Hello, world!\\n");',
                    5: "    return 0;",
                    6: "}",
                },
            )
        }

        report.build_tree_from_coverage(mock_file2cov)
        index_path = report.generate_report()

        # Check that files were created
        assert os.path.exists(index_path)
        assert os.path.exists(os.path.join(temp_output_dir, "coverage_index.json"))

        # Check that index.html contains expected content
        with open(index_path) as f:
            html_content = f.read()
            assert "Coverage:" in html_content
            assert "src" in html_content  # Should show src directory

    def test_coverage_class_integration(self, temp_project_dir, temp_output_dir):
        """Test integration with Coverage class."""
        coverage = Coverage.get_instance(
            external_instr=False, project_dir=str(temp_project_dir)
        )

        # Coverage report dir is auto-set to <cwd>/coverage
        assert coverage.report_output_dir is not None
        assert coverage.report_output_dir.endswith("coverage")
        index_path = coverage.generate_coverage_report()
        if index_path:
            assert os.path.exists(index_path)

    def test_summary_nested_directory(self):
        """Test that intermediate directory levels are preserved in the report."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = Path(tmpdir) / "myproject"
            project_dir.mkdir()

            # Create deeply nested directory structure
            # myproject/
            #   src/
            #     module1/
            #       file1.c
            #     module2/
            #       submodule/
            #         file2.c
            #   lib/
            #     core/
            #       util.c

            src_dir = project_dir / "src"
            src_dir.mkdir()

            module1_dir = src_dir / "module1"
            module1_dir.mkdir()
            file1 = module1_dir / "file1.c"
            file1.write_text("int func1() { return 1; }\nint func2() { return 2; }\n")

            module2_dir = src_dir / "module2"
            module2_dir.mkdir()
            submodule_dir = module2_dir / "submodule"
            submodule_dir.mkdir()
            file2 = submodule_dir / "file2.c"
            file2.write_text("int func3() { return 3; }\n")

            lib_dir = project_dir / "lib"
            lib_dir.mkdir()
            core_dir = lib_dir / "core"
            core_dir.mkdir()
            file3 = core_dir / "util.c"
            file3.write_text("int util() { return 0; }\n")

            # Create coverage report
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()

            report = CoverageReport(str(project_dir), str(output_dir))

            # Mock coverage data
            mock_file2cov = {
                str(file1): MockTraceCollector(
                    coverage_data={1: 5, 2: 0},
                    content_data={
                        1: "int func1() { return 1; }",
                        2: "int func2() { return 2; }",
                    },
                ),
                str(file2): MockTraceCollector(
                    coverage_data={1: 3}, content_data={1: "int func3() { return 3; }"}
                ),
                str(file3): MockTraceCollector(
                    coverage_data={1: 0}, content_data={1: "int util() { return 0; }"}
                ),
            }

            report.build_tree_from_coverage(mock_file2cov)
            report.generate_report()

            # Verify JSON structure has all intermediate directories
            import json

            json_path = output_dir / "coverage_index.json"
            assert json_path.exists()

            with open(json_path) as f:
                data = json.load(f)

            # Check root
            assert data["name"] == "myproject"
            assert "src" in data["children"]
            assert "lib" in data["children"]

            # Check src intermediate levels
            src_node = data["children"]["src"]
            assert not src_node["is_file"]
            assert "module1" in src_node["children"]
            assert "module2" in src_node["children"]

            # Check module1 contains file1.c
            module1_node = src_node["children"]["module1"]
            assert not module1_node["is_file"]
            assert "file1.c" in module1_node["children"]
            assert module1_node["children"]["file1.c"]["is_file"]

            # Check module2 -> submodule nesting
            module2_node = src_node["children"]["module2"]
            assert not module2_node["is_file"]
            assert "submodule" in module2_node["children"]

            submodule_node = module2_node["children"]["submodule"]
            assert not submodule_node["is_file"]
            assert "file2.c" in submodule_node["children"]
            assert submodule_node["children"]["file2.c"]["is_file"]

            # Check lib -> core nesting
            lib_node = data["children"]["lib"]
            assert not lib_node["is_file"]
            assert "core" in lib_node["children"]

            core_node = lib_node["children"]["core"]
            assert not core_node["is_file"]
            assert "util.c" in core_node["children"]
            assert core_node["children"]["util.c"]["is_file"]

            # Verify stats are aggregated correctly
            # file1.c: 1/2 covered
            assert module1_node["stats"]["lines_covered"] == 1
            assert module1_node["stats"]["lines_total"] == 2

            # submodule: 1/1 covered
            assert submodule_node["stats"]["lines_covered"] == 1
            assert submodule_node["stats"]["lines_total"] == 1

            # module2 should have same as submodule
            assert module2_node["stats"]["lines_covered"] == 1
            assert module2_node["stats"]["lines_total"] == 1

            # src should aggregate module1 + module2
            assert src_node["stats"]["lines_covered"] == 2  # 1 + 1
            assert src_node["stats"]["lines_total"] == 3  # 2 + 1

            # lib -> core -> util.c: 0/1 covered
            assert core_node["stats"]["lines_covered"] == 0
            assert core_node["stats"]["lines_total"] == 1

            # Root should aggregate everything
            assert data["stats"]["lines_covered"] == 2  # 1 + 1 + 0
            assert data["stats"]["lines_total"] == 4  # 2 + 1 + 1

            # Check that HTML files were created for all directories
            assert (output_dir / "index.html").exists()  # root
            assert (output_dir / "src_index.html").exists()
            assert (output_dir / "src_module1_index.html").exists()
            assert (output_dir / "src_module2_index.html").exists()
            assert (output_dir / "src_module2_submodule_index.html").exists()
            assert (output_dir / "lib_index.html").exists()
            assert (output_dir / "lib_core_index.html").exists()

            # Check HTML content includes intermediate directories
            with open(output_dir / "src_index.html") as f:
                html_content = f.read()
                assert "module1" in html_content
                assert "module2" in html_content

            with open(output_dir / "src_module2_index.html") as f:
                html_content = f.read()
                assert "submodule" in html_content


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
    shutil.rmtree("coverage", ignore_errors=True)

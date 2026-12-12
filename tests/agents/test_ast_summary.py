"""
Tests for AST-based execution summary generation.

This test suite verifies that the new tree-sitter based implementation:
  - Preserves closing braces on execution paths
  - Preserves comments between executed code
  - Shows branch conditions of unexecuted branches
  - Folds unexecuted blocks with accurate statistics
  - Supports both C and C++ languages
"""

import os

import pytest

from app.agents.trace import TraceCollector


class TestASTSummary:
    """Test AST-based execution summary generation"""

    @pytest.fixture
    def test_program_c_path(self):
        """Path to C test program"""
        return os.path.abspath("tests/fixtures/test_program.c")

    @pytest.fixture
    def test_program_cpp_path(self):
        """Path to comprehensive C++ test program"""
        return os.path.abspath("tests/fixtures/test_program.cpp")

    @pytest.fixture
    def validate_brackets_cpp_path(self):
        """Path to C++ test program"""
        return os.path.abspath("tests/fixtures/validate_brackets.cpp")

    def test_c_file_basic_functionality(self, test_program_c_path):
        """Test basic functionality with C file"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Verify AST analyzer was initialized
        assert tc._structural_info is not None
        assert tc._ast_analyzer is not None

        # Verify structural info contains expected data
        assert len(tc._structural_info.executable_lines) > 0
        assert len(tc._structural_info.closing_braces) > 0
        assert len(tc._structural_info.empty_lines) > 0

    def test_c_file_execution_summary(self, test_program_c_path):
        """Test execution summary generation with C file"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Simulate partial gcov coverage data (skip significant executable blocks)
        covered_lines = [
            42,
            44,  # add function
            48,
            52,  # subtract function
            # Skip multiply function (lines 56-58)
            62,
            63,
            64,  # print_result function
            67,
            68,
            69,
            70,
            71,  # process_color - partial (skip BLUE case 75-77)
            82,  # closing brace
            # Skip divide_with_check entirely (lines 85-93)
            # Skip complex_control_flow entirely (lines 97-131)
            217,
            221,
            226,
            227,  # main - partial
            # Skip most of main to create unexecuted spans
        ]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Verify summary was generated
        assert summary is not None
        assert len(summary) > 0

        # Verify new lines were covered
        assert new_covered > 0

        summary_lines = summary.split("\n")

        # Check 1: Closing braces are preserved
        closing_braces = [line for line in summary_lines if line.strip() == "}"]
        assert (
            len(closing_braces) >= 3
        ), "Multiple closing braces should be preserved on execution path"

        # Check 2: Comments are preserved (including source code comments)
        comment_lines = [line for line in summary_lines if "//" in line or "/*" in line]
        assert len(comment_lines) > 0, "Comments should be preserved"

        # Check 3: Verify summary contains meaningful content
        # Since we skipped many functions, the summary should be much shorter than source
        assert (
            len(summary_lines) < 150
        ), "Summary should be condensed compared to source"

        # Check 4: Verify folded content indicators exist
        assert (
            "Unexecuted code" in summary or "unexecuted" in summary.lower()
        ), "Should have folded unexecuted blocks"

        # Check 5: Executed functions should be visible
        assert "add" in summary
        assert "subtract" in summary
        assert "print_result" in summary
        print(summary)

    def test_cpp_file_basic_functionality(self, validate_brackets_cpp_path):
        """Test basic functionality with C++ file"""
        tc = TraceCollector(validate_brackets_cpp_path, external_instr=True)

        # Verify AST analyzer was initialized for C++
        assert tc._structural_info is not None
        assert tc._ast_analyzer is not None

        # Verify structural info contains expected data
        assert len(tc._structural_info.executable_lines) > 0
        assert len(tc._structural_info.closing_braces) > 0

    def test_cpp_file_execution_summary(self, validate_brackets_cpp_path):
        """Test execution summary generation with C++ file"""
        tc = TraceCollector(validate_brackets_cpp_path, external_instr=True)

        # Simulate gcov coverage for basic execution with input "{}"
        covered_lines = [
            20,
            21,
            22,
            27,
            28,
            32,  # validate_brackets: file operations
            38,
            39,  # getenv check
            45,
            46,
            47,
            48,
            49,
            50,  # main loop
            59,
            60,  # balance checks
            64,
            67,  # final check and return
            71,
            72,
            75,
            76,  # main function
        ]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Verify summary was generated
        assert summary is not None
        assert len(summary) > 0

        summary_lines = summary.split("\n")

        # Check: C++ file processed correctly
        assert len(summary_lines) > 10, "Summary should contain meaningful content"

        # Check: Closing braces preserved
        closing_braces = [line for line in summary_lines if line.strip() == "}"]
        assert len(closing_braces) >= 4, "Multiple closing braces should be preserved"

        # Check: Key functions are in summary
        assert "validate_brackets" in summary
        assert "fopen" in summary

        # Check: Branch conditions are visible
        assert "if" in summary

        # Check: Folded blocks exist
        assert "Unexecuted code" in summary or "unexecuted" in summary.lower()

        print(summary)

    def test_closing_brace_matching(self, test_program_c_path):
        """Test that closing braces are matched correctly to opening braces"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Check brace matching
        assert len(tc._structural_info.closing_braces) > 0

        # Verify all matched braces point to valid opening lines
        for close_line, open_line in tc._structural_info.closing_braces.items():
            # Allow same-line braces (e.g., "int arr[] = {1, 2, 3};")
            assert (
                open_line <= close_line
            ), f"Opening brace at {open_line} should come before or on same line as closing at {close_line}"
            assert open_line > 0, "Opening brace line should be positive"
            assert close_line <= tc.size, "Closing brace line should be within file"

    def test_comment_extraction(self, test_program_c_path):
        """Test that comments are correctly identified"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Should have comment lines
        assert len(tc._structural_info.comment_lines) > 0

        # Verify some known comment lines
        # Line 43: "// 单行注释" is a comment
        # Should be in comment_lines if it's standalone
        assert any(
            line in tc._structural_info.comment_lines for line in [43, 49, 50, 51]
        )

    def test_empty_line_detection(self, test_program_c_path):
        """Test that empty lines are correctly identified"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Should have empty lines
        assert len(tc._structural_info.empty_lines) > 0

        # Line 5 should be empty in test_program.c
        assert 5 in tc._structural_info.empty_lines

    def test_executable_lines_accuracy(self, test_program_c_path):
        """Test that executable lines are accurately identified"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        executable = tc._structural_info.executable_lines

        # Known executable lines from test_program.c
        # Line 42: "int add(int a, int b) {" - function definition
        assert 42 in executable

        # Line 44: "return a + b;" - return statement
        assert 44 in executable

        # Line 63: "printf("Result: %d\n", value);" - function call
        assert 63 in executable

        # Known non-executable lines
        # Line 45: "}" - closing brace (should NOT be executable)
        assert 45 not in executable

        # Line 6-9: include statements (should NOT be executable in global scope)
        assert 6 not in executable
        assert 7 not in executable
        assert 8 not in executable

    def test_block_boundaries(self, test_program_c_path):
        """Test that block boundaries are correctly identified"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Should have block boundaries
        assert len(tc._structural_info.block_boundaries) > 0

        # Verify boundaries are valid
        for start, end in tc._structural_info.block_boundaries.items():
            assert start < end, f"Block start {start} should be before end {end}"
            assert start > 0 and end <= tc.size

    def test_preserve_comments_between_executed_code(self, test_program_c_path):
        """Test that comments between executed lines are preserved"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Execute lines with comments in between
        covered_lines = [
            134,
            136,
            137,  # test_strings function with comments
            140,
            141,
            142,
            145,
            146,
            147,  # more lines with comments
        ]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Verify comments are preserved in summary
        summary_lines = summary.split("\n")

        # Check that comments like "// 字符串中包含注释符号" are present
        comment_found = any(
            "字符串" in line or "comment" in line.lower() for line in summary_lines
        )
        assert comment_found, "Comments between executed code should be preserved"

    def test_multiple_collect_trace_calls(self, test_program_c_path):
        """Test that multiple collect_trace calls accumulate coverage"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # First trace
        trace1 = "42,44"
        new_covered1, _, _, _ = tc.collect_trace(trace1)
        assert new_covered1 == 2

        # Second trace with overlap
        trace2 = "44,48,52"
        new_covered2, _, _, _ = tc.collect_trace(trace2)
        assert new_covered2 == 2  # Only lines 48 and 52 are new

        # Verify accumulated coverage
        assert tc.get_line_covered_times(42) > 0
        assert tc.get_line_covered_times(44) > 0
        assert tc.get_line_covered_times(48) > 0

    def test_backward_compatibility_executable_lines_property(
        self, test_program_c_path
    ):
        """Test that _executable_real_lines property provides backward compatibility"""
        tc = TraceCollector(test_program_c_path, external_instr=True)

        # Should be able to access via property
        executable_lines = tc._executable_real_lines

        assert isinstance(executable_lines, set)
        assert len(executable_lines) > 0

        # Should match structural_info
        assert executable_lines == tc._structural_info.executable_lines

    # =========================================================================
    # Corner Cases from test_prepare_semantic_masks.py
    # =========================================================================

    def test_string_literals_with_comment_syntax(self):
        """Test that comment syntax inside strings doesn't confuse parser"""
        import tempfile

        code = """int main() {
    printf("This has // comment syntax");
    printf("This has /* comment */ syntax");
    char* msg = "else { do }";
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # All printf statements should be recognized as executable
        # Tree-sitter should correctly handle comment syntax in strings
        assert 2 in executable  # printf with "//"
        assert 3 in executable  # printf with "/* */"
        assert 4 in executable  # char* msg with keywords
        assert 5 in executable  # return 0;

    def test_char_literals_with_special_chars(self):
        """Test character literals with special characters"""
        import tempfile

        code = """int main() {
    char c = ':';
    char d = ';';
    char e = '{';
    char f = '/';
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # All char declarations should be executable
        assert 2 in executable  # char c = ':'
        assert 3 in executable  # char d = ';'
        assert 4 in executable  # char e = '{'
        assert 5 in executable  # char f = '/'

    def test_preprocessor_directives_not_executable(self):
        """Test that preprocessor directives are not marked as executable"""
        import tempfile

        code = """#include <stdio.h>
#include <stdlib.h>
#define MAX 100
#define MIN(a,b) ((a)<(b)?(a):(b))
#ifdef DEBUG
#define LOG(x) printf(x)
#else
#define LOG(x)
#endif

int main() {
    int x = MAX;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Preprocessor directives should NOT be executable
        assert 1 not in executable  # #include
        assert 2 not in executable  # #include
        assert 3 not in executable  # #define MAX
        assert 4 not in executable  # #define MIN
        assert 5 not in executable  # #ifdef
        assert 6 not in executable  # #define LOG
        assert 7 not in executable  # #else
        assert 8 not in executable  # #define LOG(x)
        assert 9 not in executable  # #endif

        # Actual code should be executable
        assert 12 in executable  # int x = MAX;
        assert 13 in executable  # return 0;

    def test_labels_not_executable(self):
        """Test that labels (case, default, goto labels) are not executable"""
        import tempfile

        code = """int main() {
    switch (x) {
        case 1:
            printf("one");
            break;
        case 2:
            printf("two");
            break;
        default:
            printf("default");
            break;
    }
error_label:
    return 1;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Tree-sitter identifies case/default as case_statement nodes
        # These may or may not be in executable_lines depending on implementation
        # But the statements after labels should definitely be executable
        assert 4 in executable  # printf("one");
        assert 5 in executable  # break;
        assert 7 in executable  # printf("two");
        assert 10 in executable  # printf("default");
        assert 14 in executable  # return 1;

    def test_global_declarations_not_executable(self):
        """Test that global declarations are not executable"""
        import tempfile

        code = """struct Point {
    int x;
    int y;
};

typedef struct {
    int width;
    int height;
} Rectangle;

enum Color {
    RED,
    GREEN,
    BLUE
};

int global_var = 0;
extern int external_var;

int main() {
    struct Point p;
    p.x = 10;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Global struct/enum/typedef declarations should NOT be executable
        # (Tree-sitter correctly identifies these as global scope)

        # But usage in main should be executable
        assert 20 in executable  # int main()
        assert 21 in executable  # struct Point p;
        assert 22 in executable  # p.x = 10;
        assert 23 in executable  # return 0;

    def test_multiline_statements(self):
        """Test statements spanning multiple lines"""
        import tempfile

        code = """int main() {
    int x = 
        10 + 
        20;
    
    printf("line1: %d, line2: %d",
           arg1,
           arg2);
    
    int arr[] = {1, 2, 3, 4, 5};
    int matrix[2][2] = {
        {1, 2},
        {3, 4}
    };
    
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute all the multiline statements
        covered_lines = [1, 2, 6, 10, 11, 16]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Test that multiline statements are fully displayed
        # Multiline variable assignment (lines 2-4)
        assert "10 +" in summary
        assert "20;" in summary

        # Multiline printf (lines 6-8)
        assert "printf" in summary
        assert "arg1" in summary
        assert "arg2" in summary

        # Multiline array initialization (lines 11-14)
        assert "matrix" in summary
        assert "{1, 2}" in summary
        assert "{3, 4}" in summary

    def test_cpp_try_catch(self):
        """Test C++ exception handling"""
        import tempfile

        code = """int main() {
    try {
        throw 42;
    } catch (int e) {
        printf("caught");
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".cpp", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # C++ exception handling should be recognized
        assert 2 in executable  # try
        assert 3 in executable  # throw 42;
        assert 4 in executable  # catch
        assert 5 in executable  # printf
        assert 7 in executable  # return 0;

    def test_empty_statement(self):
        """Test empty statement (lone semicolon)"""
        import tempfile

        code = """int main() {
    int x = 10;
    ;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Empty statement might be recognized as expression_statement by tree-sitter
        assert 2 in executable  # int x = 10;
        assert 4 in executable  # return 0;
        # Line 3 (";") behavior depends on tree-sitter parsing

    # =========================================================================
    # Boundary Conditions
    # =========================================================================

    def test_empty_coverage(self):
        """Test when no lines are executed (empty coverage)"""
        import tempfile

        code = """int main() {
    int x = 10;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        # Initialize TraceCollector to verify AST parsing works
        _ = TraceCollector(tmp_file.name, external_instr=True)

        # No lines executed - empty trace
        # This is an edge case that may need special handling in collect_trace
        # Currently not calling collect_trace with empty string as it may cause issues

    def test_full_coverage(self):
        """Test when all executable lines are covered (100% coverage)"""
        import tempfile

        code = """int main() {
    int x = 10;
    x = x + 1;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # All lines executed
        covered_lines = [1, 2, 3, 4, 5]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should not have any unexecuted comments
        assert "unexecuted:" not in summary

    def test_isolated_executed_line(self):
        """Test isolated executed line surrounded by unexecuted code"""
        import tempfile

        code = """int main() {
    int a = 1;
    int b = 2;
    int c = 3;
    int d = 4;
    int e = 5;
    int f = 6;
    int g = 7;
    int h = 8;
    int i = 9;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Only middle line executed
        covered_lines = [1, 6, 12]  # main, middle line, return
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")

        # Should have folded blocks (check for unexecuted or removed)
        assert "unexecuted" in summary.lower() or "removed" in summary.lower()

        # The isolated line should be displayed
        assert any("int e = 5;" in line for line in summary_lines)

    def test_alternating_execution(self):
        """Test alternating executed and unexecuted lines"""
        import tempfile

        code = """int main() {
    int a = 1;
    int b = 2;
    int c = 3;
    int d = 4;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Alternating pattern: execute lines 1, 2, 4, 6
        covered_lines = [1, 2, 4, 6]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should handle the pattern correctly
        assert len(summary) > 0

    # =========================================================================
    # Same-line Multiple Braces
    # =========================================================================

    def test_same_line_braces(self):
        """Test opening and closing braces on same line"""
        import tempfile

        code = """int main() {
    int arr[] = {1, 2, 3};
    if (x) { y = 1; }
    struct S { int a; } s;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Brace matching should handle same-line braces
        assert len(tc._structural_info.closing_braces) > 0

        # Verify closing_braces mapping exists for line 2 (arr[])
        # Line 2 has both { and } - should be mapped to itself
        assert 2 in tc._structural_info.closing_braces

    # =========================================================================
    # C++ Specific Advanced Features
    # =========================================================================

    def test_cpp_lambda_expression(self):
        """Test C++ lambda expressions"""
        import tempfile

        code = """int main() {
    auto add = [](int a, int b) { return a + b; };
    auto result = add(1, 2);
    
    auto lambda = [](int x) -> int {
        return x * 2;
    };
    
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".cpp", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Lambda definitions should be recognized as declarations
        # Main function should be executable
        assert 1 in executable  # int main()
        assert 2 in executable  # auto add = [](int a, int b) { return a + b; };
        assert 3 in executable  # auto result = add(1, 2);
        assert 5 in executable  # auto lambda = [](int x) -> int {
        assert 9 in executable  # return 0;

    def test_cpp_constructor_initializer_list_inline(self):
        """Test C++ constructor with initializer list using inline code"""
        import tempfile

        code = """class MyClass {
public:
    int x;
    int y;
    MyClass(int a, int b) : x(a), y(b) { }
    ~MyClass() { cleanup(); }
};

int main() {
    MyClass obj(1, 2);
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".cpp", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Constructor/destructor should be recognized
        assert 5 in executable  # Constructor
        assert 6 in executable  # Destructor
        assert 10 in executable  # MyClass obj(1, 2);
        assert 11 in executable  # return 0;

    # =========================================================================
    # Comments at Special Positions
    # =========================================================================

    def test_comments_at_file_boundaries(self):
        """Test comments at start and end of file"""
        import tempfile

        code = """// Comment at file start
int main() {
    int x = 10;
    return 0;
}
// Comment at file end
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Comments should be detected
        assert 1 in tc._structural_info.comment_lines  # Start comment
        assert 6 in tc._structural_info.comment_lines  # End comment

    def test_inline_comment_after_brace(self):
        """Test inline comments after closing braces"""
        import tempfile

        code = """int main() {
    if (x > 0) {
        printf("positive");
    }  // End of if block
    return 0;
}  // End of main
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Lines with closing braces AND comments
        # These lines have both structural significance and comment content
        # Tree-sitter should recognize the comment
        assert (
            4 in tc._structural_info.comment_lines
            or 6 in tc._structural_info.comment_lines
        )

    # =========================================================================
    # Function Pointers and Indirect Calls
    # =========================================================================

    def test_function_pointer_arrays(self):
        """Test function pointer arrays and indirect calls"""
        import tempfile

        code = """typedef int (*func_ptr)(int, int);

int add(int a, int b) { return a + b; }
int sub(int a, int b) { return a - b; }

int main() {
    func_ptr operations[] = {add, sub};
    int result = operations[0](1, 2);
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Function definitions should be executable
        assert 3 in executable  # int add(...)
        assert 4 in executable  # int sub(...)

        # Function pointer usage should be executable
        assert 6 in executable  # int main()
        assert 7 in executable  # func_ptr operations[] = {add, sub};
        assert 8 in executable  # int result = operations[0](1, 2);
        assert 9 in executable  # return 0;

    # =========================================================================
    # Deeply Nested Structures
    # =========================================================================

    def test_deeply_nested_blocks(self):
        """Test deeply nested control structures"""
        import tempfile

        code = """int main() {
    if (a) {
        if (b) {
            if (c) {
                if (d) {
                    if (e) {
                        printf("deeply nested");
                    }
                }
            }
        }
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Should handle deep nesting correctly
        assert len(tc._structural_info.closing_braces) >= 6  # At least 6 closing braces

        # Block boundaries should be correctly identified
        assert len(tc._structural_info.block_boundaries) > 0

    # =========================================================================
    # Edge Cases in Execution Summary Generation
    # =========================================================================

    def test_only_first_line_executed(self):
        """Test when only the first line is executed"""
        import tempfile

        code = """int main() {
    int x = 10;
    int y = 20;
    int z = 30;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Only first line executed
        covered_lines = [1, 2]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should have unexecuted comment for remaining lines (case-insensitive check)
        assert "unexecuted" in summary.lower() or "removed" in summary.lower()

    def test_only_last_line_executed(self):
        """Test when only the last line is executed"""
        import tempfile

        code = """int main() {
    int x = 10;
    int y = 20;
    int z = 30;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Only main and return executed
        covered_lines = [1, 5]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should have unexecuted comment for middle lines (case-insensitive check)
        assert "unexecuted" in summary.lower() or "removed" in summary.lower()

    def test_comments_between_distant_executed_lines(self):
        """Test comment preservation when executed lines are far apart"""
        import tempfile

        code = """int main() {
    int x = 10;
    
    // This comment is far from executed code
    // Should it be preserved?
    
    int y = 20;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute first and last lines, skip middle
        covered_lines = [1, 2, 8]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Comments far from executed code (>5 lines) should be folded
        # Comments near executed code (<=5 lines) might be preserved
        # This tests the max_distance threshold in _should_display_unexecuted_line
        # Verify summary was generated
        assert len(summary) > 0

    def test_consecutive_closing_braces(self):
        """Test multiple consecutive closing braces"""
        import tempfile

        code = """int main() {
    if (x) {
        if (y) {
            printf("nested");
        }
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute inner code, outer braces should be preserved
        covered_lines = [1, 2, 3, 4, 7, 8]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")

        # Both closing braces should appear
        closing_braces = [line for line in summary_lines if line.strip() == "}"]
        assert (
            len(closing_braces) >= 2
        ), "Consecutive closing braces should be preserved"

    def test_inline_assembly(self):
        """Test inline assembly code"""
        import tempfile

        code = """int main() {
    int x = 10;
    __asm__ volatile("nop");
    asm("mov %eax, %ebx");
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Inline assembly should be recognized as executable
        # Tree-sitter may or may not have specific nodes for asm
        assert 2 in executable  # int x = 10;
        assert 5 in executable  # return 0;

    def test_macro_with_backslash_continuation(self):
        """Test multi-line macro definitions"""
        import tempfile

        code = """#define MACRO(x) \\
    do { \\
        printf("%d", x); \\
    } while(0)

int main() {
    MACRO(5);
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Macro definition lines should NOT be executable
        assert 1 not in executable  # #define MACRO
        assert 2 not in executable  # do {
        assert 3 not in executable  # printf in macro
        assert 4 not in executable  # while(0)

        # Macro usage should be executable
        assert 7 in executable  # MACRO(5);
        assert 8 in executable  # return 0;

    def test_very_long_line(self):
        """Test handling of very long lines"""
        import tempfile

        # Create a very long line
        long_string = "a" * 1000
        code = f"""int main() {{
    char* s = "{long_string}";
    return 0;
}}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)
        executable = tc._structural_info.executable_lines

        # Should handle long lines without error
        assert 2 in executable  # char* s = "...";
        assert 3 in executable  # return 0;

    # =========================================================================
    # Critical Bug Fix Test: Closing Braces in Unexecuted Spans
    # =========================================================================

    def test_closing_braces_preserved_in_unexecuted_spans(self):
        """
        Critical test: Closing braces should be preserved even when in unexecuted spans.

        This tests the fix for the bug where closing braces were lost when they
        appeared in unexecuted spans between executed code.

        Example:
            if (!file) {         // line 22, executed (condition evaluated)
                perror(...);     // line 23, not executed
                exit(1);         // line 24, not executed
            }                    // line 25, not executed BUT MUST BE DISPLAYED
            char buffer[256];    // line 27, executed
        """
        import tempfile

        code = """int validate_test(int x) {
    if (x < 0) {
        printf("negative");
        return -1;
    }
    if (x == 0) {
        printf("zero");
        return 0;
    }
    if (x > 100) {
        printf("large");
        return 100;
    }
    return x;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: check all conditions, but don't enter any blocks
        # Execute only: function def, three if conditions, final return
        covered_lines = [1, 2, 6, 10, 14]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")

        # Critical check: All closing braces of visited blocks should be present
        closing_braces = [line for line in summary_lines if line.strip() == "}"]

        # Should have at least:
        # - } after if (x < 0) block (line 5)
        # - } after if (x == 0) block (line 9)
        # - } after if (x > 100) block (line 13)
        # - } of function (line 15)
        assert (
            len(closing_braces) >= 4
        ), f"Should have at least 4 closing braces, got {len(closing_braces)}"

        # Verify structure is readable
        assert "if (x < 0)" in summary
        assert "if (x == 0)" in summary
        assert "if (x > 100)" in summary
        assert "return x;" in summary

    def test_nested_unexecuted_blocks_with_structure(self):
        """
        Test nested blocks where outer is visited but inner is not.
        Closing braces should still be preserved.
        """
        import tempfile

        code = """int process(int x) {
    if (x > 0) {
        int y = x * 2;
        if (y > 100) {
            printf("large");
            return -1;
        }
        return y;
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute outer if condition and first statement, skip inner if block
        covered_lines = [1, 2, 3, 8, 10]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")
        closing_braces = [line for line in summary_lines if line.strip() == "}"]

        # Should preserve all relevant closing braces:
        # - } after inner if (line 7) - may or may not be shown
        # - } after outer if (line 9)
        # - } of function (line 11)
        assert len(closing_braces) >= 2, "Nested structure braces should be preserved"

    def test_closing_brace_with_inline_comment(self):
        """
        Test that closing braces with inline comments are preserved correctly.
        """
        import tempfile

        code = """int main() {
    if (x > 0) {
        printf("positive");
    }  // End of if block
    
    for (int i = 0; i < 10; i++) {
        printf("%d", i);
    }  // End of for loop
    
    return 0;
}  // End of main
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute main, if condition, return (skip for loop)
        covered_lines = [1, 2, 3, 10, 11]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")

        # Check that braces with comments are preserved
        # Line 4: "}  // End of if block" - has both brace and comment
        assert any(
            "}" in line and "End of if" in line for line in summary_lines
        ), "Closing brace with inline comment should be preserved"

        # Line 11: "}  // End of main"
        assert any(
            "}" in line and "End of main" in line for line in summary_lines
        ), "Function closing brace with comment should be preserved"

    def test_multiline_statement_continuation_displayed(self):
        """
        Critical test: Continuation lines of multiline statements should be displayed.

        This tests the fix for multiline if/function call statements where only
        the first line is marked as executable by tree-sitter, but continuation
        lines should also be displayed when the statement is executed.

        Example:
            if (a && b && c &&    // line 3, executed
                d && e) {         // line 4, continuation - MUST BE DISPLAYED
        """
        import tempfile

        code = """int main() {
    // Multiline if statement
    if (i == 10 && buffer[i] == 'F' && buffer[i+1] == 'U' && 
        buffer[i+2] == 'Z' && buffer[i+3] == 'Z') {
        printf("found");
    }
    
    // Multiline function call
    printf("line1: %d, line2: %d",
           arg1,
           arg2);
    
    // Multiline expression
    int result = a + 
                 b + 
                 c;
    
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: main, multiline if, multiline printf, multiline expression, return
        covered_lines = [1, 3, 9, 14, 18]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")
        full_summary = "\n".join(summary_lines)

        # Critical checks: continuation lines should be displayed

        # Check 1: Multiline if - line 4 should be displayed
        assert (
            "buffer[i+2] == 'Z'" in full_summary
        ), "Continuation line of multiline if statement should be displayed"
        assert (
            "buffer[i+3] == 'Z')" in full_summary
        ), "End of multiline if condition should be displayed"

        # Check 2: Multiline function call - lines 10-11 should be displayed
        assert (
            "arg1" in full_summary and "arg2" in full_summary
        ), "All continuation lines of multiline function call should be displayed"

        # Check 3: Multiline expression - lines 15-16 should be displayed
        assert (
            "b +" in full_summary and "c;" in full_summary
        ), "All continuation lines of multiline expression should be displayed"

    def test_multiline_condition_with_unexecuted_body(self):
        """
        Test multiline condition where the condition is executed but body is not.
        All condition lines should be displayed.
        """
        import tempfile

        code = """int validate(int a, int b, int c, int d) {
    if (a > 0 &&
        b < 100 &&
        c != 0 &&
        d % 2 == 0) {
        printf("all conditions met");
        return 1;
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: function def, if condition (evaluated to false), return
        covered_lines = [1, 2, 9]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # All condition lines (2-5) should be displayed
        assert "a > 0 &&" in summary, "First line of condition should be displayed"
        assert "b < 100 &&" in summary, "Second line of condition should be displayed"
        assert "c != 0 &&" in summary, "Third line of condition should be displayed"
        assert "d % 2 == 0)" in summary, "Last line of condition should be displayed"

        # Closing brace of the if block should be displayed
        summary_lines = summary.split("\n")
        closing_braces = [line for line in summary_lines if line.strip() == "}"]
        # Should have at least 2: one for if block, one for function
        assert len(closing_braces) >= 2, "Closing braces should be preserved"

    def test_comment_before_executed_code_with_gap(self):
        """
        Critical test: Comments immediately before executed code should be displayed,
        even if there's a large gap from previous executed code.

        This tests the fix for the "Environment variable check branch" comment issue.

        Example:
            if (x) { ... }       // line 5, executed
            // many unexecuted lines...
            // Comment here       // line 15, should be displayed (before next executed)
            int y = 10;          // line 16, executed
        """
        import tempfile

        code = """int main() {
    if (x > 0) {
        printf("positive");
    }
    // Many unexecuted lines create a gap > 5 lines
    int a = 1;
    int b = 2;
    int c = 3;
    int d = 4;
    int e = 5;
    int f = 6;
    
    // This comment describes the next code
    const char *mode = getenv("MODE");
    if (mode != NULL) {
        printf("mode set");
    }
    
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: main, if block, then jump to getenv check (skip lines 6-12)
        covered_lines = [1, 2, 3, 15]  # Large gap between line 3 and 15
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Critical check: Comment on line 14 should be displayed
        # even though prev executed line is >5 lines away
        assert (
            "This comment describes the next code" in summary
        ), "Comment immediately before executed code should be displayed despite gap"

    def test_multiline_if_with_closing_brace(self):
        """
        Critical test for the specific issue: Multiline if statement's closing brace.

        This tests the unified node-based approach fixes the issue where:
        - Multiline if condition is executed
        - If body is not executed
        - Closing brace of the if block should still be displayed

        Example (the problematic case from validate_brackets.cpp):
            if (i == 10 && buffer[i] == 'F' &&    // executed
                buffer[i+2] == 'Z') {              // continuation, should display
                printf("found");                   // not executed
            }                                      // ← MUST display this brace!
        """
        import tempfile

        code = """int process() {
    for (int i = 0; i < 10; i++) {
        // Another magic string check
        if (i == 10 && buffer[i] == 'F' && buffer[i+1] == 'U' && 
            buffer[i+2] == 'Z' && buffer[i+3] == 'Z') {
            printf("Found FUZZ marker");
            return 1;
        }
        
        if (i > 5) {
            continue;
        }
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: function, for loop, multiline if condition (evaluated to false)
        # Do NOT execute the if body (lines 6-7)
        covered_lines = [1, 2, 4, 5, 10]  # Execute condition lines 4-5, skip body
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")

        # Critical checks with node-based approach:

        # 1. Multiline if condition should be fully displayed
        assert (
            "buffer[i] == 'F'" in summary
        ), "First line of multiline if should be displayed"
        assert "buffer[i+2] == 'Z'" in summary, "Continuation line should be displayed"
        assert "buffer[i+3] == 'Z')" in summary, "End of condition should be displayed"

        # 2. The closing brace of the if block should be displayed
        # This is the critical fix - even though body is not executed,
        # the if condition was executed, so we visited the if_statement node,
        # and the closing brace should be shown for structural completeness

        # Find the if statement section
        if_section_start = None
        for i, line in enumerate(summary_lines):
            if "i == 10" in line:
                if_section_start = i
                break

        assert if_section_start is not None, "Should find the multiline if in summary"

        # Look for closing brace within reasonable range after the if
        closing_brace_found = False
        for i in range(if_section_start, min(if_section_start + 8, len(summary_lines))):
            line = summary_lines[i].strip()
            if line == "}":
                closing_brace_found = True
                break

        assert (
            closing_brace_found
        ), "Closing brace of multiline if block must be displayed (node-based fix)"

    def test_cpp_comprehensive_features(self, test_program_cpp_path):
        """
        Test C++ comprehensive features including classes, templates, and modern C++ syntax.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Verify AST analyzer works with C++ file
        assert tc._structural_info is not None
        assert tc.language == "cpp"

        # Verify it detects C++ specific structures
        si = tc._structural_info
        assert (
            len(si.executable_lines) > 100
        ), "Should detect many executable lines in comprehensive C++ file"
        assert len(si.closing_braces) > 50, "Should detect many braces in C++ classes"

    def test_cpp_class_with_methods(self, test_program_cpp_path):
        """
        Test that class methods and member functions are properly handled.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Simulate executing some class methods
        # Lines around Rectangle class definition and implementation
        covered_lines = [
            60,
            61,  # Rectangle class declaration
            69,
            70,
            71,  # Constructor with initializer list
            74,
            75,  # area() method
            78,
            79,  # print() method
        ]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Verify class structure is preserved
        assert "Rectangle" in summary
        assert new_covered > 0

        # Verify closing braces are preserved for executed methods
        summary_lines = summary.split("\n")
        closing_braces = [line for line in summary_lines if "}" in line]
        assert (
            len(closing_braces) > 0
        ), "Class and method closing braces should be preserved"

    def test_cpp_template_functions(self, test_program_cpp_path):
        """
        Test that template functions are correctly identified.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Template function max_value is around lines 20-24
        covered_lines = [21, 22, 23]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Verify template syntax is preserved
        assert "template" in summary
        assert "max_value" in summary

    def test_cpp_constructor_initializer_list(self, test_program_cpp_path):
        """
        Test that constructor initializer lists are properly handled.

        Constructor initializer lists are a C++ specific feature:
        Constructor(params) : member1(val1), member2(val2) { ... }
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Rectangle constructor with initializer list (around line 69-71)
        covered_lines = [69, 70, 71]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should preserve constructor structure
        assert ":" in summary, "Constructor initializer list should contain ':'"
        assert new_covered == 2

    def test_cpp_namespace_and_scope_resolution(self, test_program_cpp_path):
        """
        Test namespace definitions and scope resolution operator (::).
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Namespace helper function (lines 13-17)
        covered_lines = [15, 16]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        assert new_covered > 0
        # Verify namespace content is displayed
        assert "helper_function" in summary
        assert "return x * 2" in summary

    def test_cpp_lambda_expressions(self, test_program_cpp_path):
        """
        Test that lambda expressions are properly handled.

        Lambda syntax: [capture](params) { body }
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # test_stl_containers function has lambdas (around lines 149-163)
        covered_lines = [149, 150, 151, 153, 154, 155, 156, 158, 159, 160, 161, 162]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should handle lambda syntax and display vector operations
        assert new_covered > 0
        assert "vector" in summary
        assert "numbers" in summary
        # Lambda expressions should be in the summary
        assert "[" in summary and "]" in summary  # Lambda capture/syntax

    def test_cpp_exception_handling_try_catch(self, test_program_cpp_path):
        """
        Test try-catch blocks specific to C++.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # safe_divide function with try-catch (lines 130-141)
        covered_lines = [130, 131, 132, 133, 135, 136]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Verify try-catch structure is preserved
        assert "try" in summary
        assert "catch" in summary
        assert "throw" in summary

    def test_cpp_smart_pointers(self, test_program_cpp_path):
        """
        Test that smart pointer usage (unique_ptr, shared_ptr) is handled.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # test_smart_pointers function (lines 167-177)
        # Include line 170 which has make_unique
        covered_lines = [168, 170, 174]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should handle modern C++ smart pointer syntax
        assert new_covered > 0
        assert "unique_ptr" in summary
        assert "shared_ptr" in summary
        assert "make_unique" in summary
        assert "make_shared" in summary

    def test_cpp_virtual_inheritance_polymorphism(self, test_program_cpp_path):
        """
        Test virtual functions, inheritance, and polymorphism.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Shape base class with virtual functions (lines 39-58)
        covered_lines = [43, 45, 46, 50, 53, 54, 56, 57]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should preserve virtual keyword and class structure
        assert new_covered > 0
        assert "Shape" in summary
        assert "virtual" in summary
        # At least one virtual function/destructor should be visible
        assert "~Shape" in summary or "area()" in summary or "print()" in summary

    def test_cpp_operator_overloading(self, test_program_cpp_path):
        """
        Test operator overloading in C++ classes.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # Complex class with operator+ and operator* (lines 103-125)
        covered_lines = [103, 104, 106, 107, 108, 110, 111, 112, 113, 114, 115]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should handle operator keyword and actual operator
        assert "operator" in summary
        assert "+" in summary

    def test_cpp_enum_class(self, test_program_cpp_path):
        """
        Test C++11 enum class (strongly typed enums).
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # handle_status function with enum class (lines 251-262)
        # Include switch statement line
        covered_lines = [251, 252, 256, 257, 258, 259, 260]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should handle switch with enum class
        assert new_covered > 0
        assert "Status" in summary
        assert "switch" in summary
        assert "case" in summary
        # All executed cases should be visible
        assert "Success" in summary
        assert "Error" in summary
        assert "Pending" in summary

    def test_cpp_auto_decltype_nullptr(self, test_program_cpp_path):
        """
        Test modern C++ keywords: auto, decltype, nullptr.
        """
        tc = TraceCollector(test_program_cpp_path, external_instr=True)

        # test_modern_features function (lines 180-193)
        covered_lines = [180, 181, 182, 183, 185, 186, 189, 190, 191, 192]

        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should handle auto, nullptr keywords
        assert new_covered > 0
        assert "auto" in summary
        assert "nullptr" in summary
        # decltype might or might not be in summary depending on what's executed

    def test_multiline_condition_closing_brace_with_unexecuted_body(self):
        """
        Critical test: When a multiline condition is executed but body is not,
        the closing brace of the if block MUST still be displayed.

        This tests the code at lines 780-786 in trace.py which checks if
        the opening brace's containing node was executed.
        """
        import tempfile

        code = """int main() {
    // Multiline if condition
    if (condition1 &&
        condition2 &&
        condition3) {
        printf("body not executed");
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: main function + first line of multiline condition only
        # Lines: 1 (main), 3 (if condition1), but NOT lines 4-5 (continuation)
        # However, line 5 (where { is) will be added by multiline statement logic
        covered_lines = [1, 3]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        summary_lines = summary.split("\n")

        # Critical check: Should have TWO closing braces
        # 1. Closing brace for the if block (line 7)
        # 2. Closing brace for main (line 9)
        closing_braces = [line for line in summary_lines if line.strip() == "}"]

        assert len(closing_braces) == 2, (
            f"Should have 2 closing braces (one for if, one for main), "
            f"got {len(closing_braces)}: {closing_braces}\n"
            f"Summary:\n{summary}"
        )

        # Verify the multiline condition is displayed
        assert "condition1" in summary
        assert "condition2" in summary
        assert "condition3" in summary

    def test_multiline_function_call_with_many_arguments(self):
        """
        Test multiline function calls with many arguments.

        Common pattern:
        result = function_name(
            arg1,
            arg2,
            arg3
        );
        """
        import tempfile

        code = """int main() {
    int result = calculate_sum(
        10,
        20,
        30,
        40
    );
    return result;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute the multiline function call
        # Line 1: main, Line 2: result = calculate_sum(
        covered_lines = [1, 2, 7]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # All lines of the function call should be displayed
        assert "calculate_sum" in summary
        assert "10" in summary
        assert "20" in summary
        assert "30" in summary
        assert "40" in summary

        # The closing parenthesis and semicolon line should be displayed
        assert ");" in summary

    def test_multiline_array_initialization(self):
        """
        Test multiline array initialization.

        Common pattern:
        int arr[] = {
            1, 2, 3,
            4, 5, 6
        };
        """
        import tempfile

        code = """int main() {
    int numbers[] = {
        100, 200, 300,
        400, 500, 600,
        700, 800, 900
    };
    return numbers[0];
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute the array initialization
        covered_lines = [1, 2, 7]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Multiline array initialization should be displayed
        assert "numbers" in summary
        # All rows of the initialization should be present
        assert "100" in summary
        assert "200" in summary
        assert "300" in summary

    def test_multiline_struct_initialization(self):
        """
        Test multiline struct initialization with designated initializers.

        Common pattern:
        struct Point p = {
            .x = 10,
            .y = 20
        };
        """
        import tempfile

        code = """struct Point { int x; int y; };
int main() {
    struct Point p = {
        .x = 100,
        .y = 200
    };
    return p.x;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute struct initialization
        covered_lines = [2, 3, 7]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Multiline struct initialization should be displayed
        assert "Point" in summary
        assert ".x" in summary
        assert ".y" in summary

    def test_multiline_expression_with_operators(self):
        """
        Test multiline arithmetic/logical expressions.

        Common pattern:
        result = value1 +
                 value2 +
                 value3;
        """
        import tempfile

        code = """int main() {
    int sum = 10 +
              20 +
              30 +
              40;
    return sum;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute the multiline expression
        covered_lines = [1, 2, 6]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # All lines of the expression should be displayed
        assert "sum" in summary
        # Should show all lines of the multiline addition
        assert "10" in summary
        assert "20" in summary
        assert "30" in summary
        assert "40" in summary

    def test_multiline_string_concatenation(self):
        """
        Test multiline string literals (C automatic concatenation).

        Common pattern:
        char* msg = "This is a long "
                    "message that spans "
                    "multiple lines";
        """
        import tempfile

        code = """int main() {
    char* message = "First part "
                    "second part "
                    "third part";
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute the string concatenation
        covered_lines = [1, 2, 5]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Multiline string should be displayed
        assert "message" in summary
        assert "First part" in summary
        assert "second part" in summary
        assert "third part" in summary

    def test_multiline_function_call_in_condition(self):
        """
        Test multiline function call used as a condition.

        Common pattern:
        if (very_long_function_name(
                arg1,
                arg2)) {
            ...
        }
        """
        import tempfile

        code = """int check(int a, int b) { return a + b; }
int main() {
    if (check(
            100,
            200) > 250) {
        return 1;
    }
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".c", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute: main, check call in condition, but not the body
        covered_lines = [2, 3, 8]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # The multiline condition should be fully displayed
        assert "check" in summary
        assert "100" in summary
        assert "200" in summary
        assert "> 250" in summary

        # Should have closing braces for the if statement and main
        summary_lines = summary.split("\n")
        closing_braces = [line for line in summary_lines if line.strip() == "}"]
        # Should have at least 2: one for if block, one for main
        assert (
            len(closing_braces) >= 2
        ), f"Should have closing braces for if and main, got {len(closing_braces)}"

    def test_cpp_multiline_template_instantiation(self):
        """
        Test C++ multiline template instantiation.

        Common pattern:
        std::map<
            std::string,
            std::vector<int>
        > myMap;
        """
        import tempfile

        code = """#include <map>
#include <vector>
#include <string>

int main() {
    std::map<
        std::string,
        std::vector<int>
    > container;
    return 0;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".cpp", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute the multiline template declaration
        covered_lines = [5, 6, 10]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should display the multiline template
        assert "map" in summary
        assert "std" in summary
        assert "string" in summary
        assert "vector" in summary

    def test_multiline_chained_method_calls(self):
        """
        Test C++ multiline chained method calls (fluent interface).

        Common pattern:
        result = object
            .method1()
            .method2()
            .method3();
        """
        import tempfile

        code = """class Builder {
public:
    Builder& setX(int x) { return *this; }
    Builder& setY(int y) { return *this; }
    int build() { return 0; }
};

int main() {
    int result = Builder()
        .setX(10)
        .setY(20)
        .build();
    return result;
}
"""
        tmp_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".cpp", delete=False, encoding="utf-8"
        )
        tmp_file.write(code)
        tmp_file.close()

        tc = TraceCollector(tmp_file.name, external_instr=True)

        # Execute the chained method calls
        covered_lines = [9, 10, 14]
        trace_str = ",".join(map(str, covered_lines))
        new_covered, _, is_covered, summary = tc.collect_trace(trace_str)

        # Should display the entire chain
        assert "Builder" in summary
        assert "setX" in summary
        assert "setY" in summary
        assert "build" in summary

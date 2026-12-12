import os

from app.agents.trace import TraceCollector

# =============================================================================
# General TraceCollector Tests
# =============================================================================


def test_init():
    # get the absolute path of the project root
    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    # build the path relative to the project root
    fixtures_dir = os.path.join(project_root, "tests/fixtures/")

    # get all the source files in the fixtures dir
    files = os.listdir(fixtures_dir)
    for file in files:
        file_path = os.path.join(fixtures_dir, file)
        if os.path.isfile(file_path) and file.endswith((".c", ".cpp")):
            trace_collector = TraceCollector(file_path)
            assert trace_collector is not None


# =============================================================================
# Tests for _count_copyright_comments Method
# =============================================================================
# This test class focuses on testing the _count_copyright_comments method
# which identifies and counts copyright notice comment blocks at the beginning
# of source code files. The method supports:
#   - Multiple comment styles: single-line (// #) and multiline (/* */ """ """)
#   - Various programming languages: C, C++, Python, Java, JavaScript, Rust
#   - Copyright keyword detection: copyright, license, author, etc.
#   - Edge cases: empty files, incomplete comments, mixed comment types
# =============================================================================


class TestCountCopyrightComments:
    """Test _count_copyright_comments method for various scenarios"""

    def test_empty_file(self, tmp_path):
        """Test empty file"""
        test_file = tmp_path / "test.c"
        test_file.write_text("")

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 0

    def test_only_empty_lines(self, tmp_path):
        """Test file with only empty lines"""
        test_file = tmp_path / "test.c"
        test_file.write_text("\n\n\n\n")

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 0

    def test_no_copyright_comments(self, tmp_path):
        """Test file without copyright comments"""
        code = """#include <stdio.h>

int main() {
    printf("Hello World");
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 0

    def test_single_line_copyright_c_style(self, tmp_path):
        """Test single-line C-style copyright comments"""
        code = """// Copyright (c) 2024 Test Author
// All rights reserved.
#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 2

    def test_multiline_copyright_c_style(self, tmp_path):
        """Test multiline C-style copyright comments (/* */)"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * All rights reserved.
 * Licensed under MIT License
 */

#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 5

    def test_multiline_copyright_same_line(self, tmp_path):
        """Test multiline comment with start and end on same line"""
        code = """/* Copyright (c) 2024 */
#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 1

    def test_python_hash_copyright(self, tmp_path):
        """Test Python-style copyright comments with hash"""
        code = """# Copyright (c) 2024 Test Author
# Licensed under MIT License
# All rights reserved.

def main():
    print("Hello")
"""
        test_file = tmp_path / "test.py"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 3

    def test_python_multiline_string_copyright(self, tmp_path):
        """Test Python multiline string copyright comments"""
        code = '''"""
Copyright (c) 2024 Test Author
Licensed under MIT License
Permission is hereby granted...
"""

def main():
    print("Hello")
'''
        test_file = tmp_path / "test.py"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 5

    def test_copyright_with_empty_lines_between(self, tmp_path):
        """Test copyright comments with empty lines in between"""
        code = """// Copyright (c) 2024 Test Author

// Licensed under MIT License
// All rights reserved.

#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should identify all consecutive comment blocks with copyright information
        assert collector.begin_copyright_lines == 4

    def test_multiple_copyright_blocks(self, tmp_path):
        """Test multiple copyright comment blocks"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * All rights reserved.
 */

// Additional license information
// Licensed under MIT License

#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should identify up to the end of the second license block
        assert collector.begin_copyright_lines == 7

    def test_comment_without_copyright_keywords(self, tmp_path):
        """Test comments without copyright keywords"""
        code = """// This is a normal comment
// Just some description
#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 0

    def test_mixed_copyright_and_normal_comments(self, tmp_path):
        """Test mixed copyright and normal comments"""
        code = """// Copyright (c) 2024 Test Author
// All rights reserved.

// This is just a regular comment
#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should only count up to the comment block with copyright keywords
        assert collector.begin_copyright_lines == 2

    def test_copyright_keywords_case_insensitive(self, tmp_path):
        """Test copyright keywords are case-insensitive"""
        code = """// COPYRIGHT (C) 2024 Test Author
// ALL RIGHTS RESERVED
#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 2

    def test_different_copyright_keywords(self, tmp_path):
        """Test different copyright keywords"""
        # Test "author" keyword
        code1 = """// Author: Test Developer
#include <stdio.h>
"""
        test_file1 = tmp_path / "test1.c"
        test_file1.write_text(code1)
        collector1 = TraceCollector(str(test_file1))
        assert collector1.begin_copyright_lines == 1

        # Test "license" keyword
        code2 = """// Licensed under Apache 2.0
#include <stdio.h>
"""
        test_file2 = tmp_path / "test2.c"
        test_file2.write_text(code2)
        collector2 = TraceCollector(str(test_file2))
        assert collector2.begin_copyright_lines == 1

        # Test "redistribution" keyword
        code3 = """// Redistribution and use in source and binary forms...
#include <stdio.h>
"""
        test_file3 = tmp_path / "test3.c"
        test_file3.write_text(code3)
        collector3 = TraceCollector(str(test_file3))
        assert collector3.begin_copyright_lines == 1

    def test_copyright_after_empty_lines(self, tmp_path):
        """Test copyright comments after leading empty lines"""
        code = """

// Copyright (c) 2024 Test Author
#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should skip leading empty lines and identify copyright comments
        assert collector.begin_copyright_lines == 3

    def test_multiline_comment_without_end_token(self, tmp_path):
        """Test multiline comment without end token (edge case)"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * All rights reserved.
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should return 0 as no complete multiline comment block was found
        assert collector.begin_copyright_lines == 0

    def test_real_code_after_copyright(self, tmp_path):
        """Test copyright comments immediately followed by actual code"""
        code = """// Copyright (c) 2024
int x = 10;

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 1

    def test_javascript_copyright(self, tmp_path):
        """Test copyright comments in JavaScript files"""
        code = """/**
 * Copyright (c) 2024 Test Author
 * Licensed under MIT
 */

function main() {
    console.log("Hello");
}
"""
        test_file = tmp_path / "test.js"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 4

    def test_java_copyright(self, tmp_path):
        """Test copyright comments in Java files"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * All rights reserved.
 */

public class Main {
    public static void main(String[] args) {
        System.out.println("Hello");
    }
}
"""
        test_file = tmp_path / "test.java"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 4

    def test_rust_copyright(self, tmp_path):
        """Test copyright comments in Rust files"""
        code = """// Copyright (c) 2024 Test Author
// Licensed under MIT or Apache-2.0

fn main() {
    println!("Hello, world!");
}
"""
        test_file = tmp_path / "test.rs"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 2

    def test_multiline_comment_with_internal_empty_lines(self, tmp_path):
        """Test multiline comment block containing empty lines inside"""
        code = """/*
 * Copyright (c) 2024 Test Author
 *
 * Licensed under MIT License

 * Permission is hereby granted...
 */

#include <stdio.h>

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should include all lines up to */ (line 7)
        assert collector.begin_copyright_lines == 7

    def test_consecutive_multiline_copyright_blocks(self, tmp_path):
        """Test multiple consecutive multiline comment blocks"""
        code = """/*
 * Copyright (c) 2024 Test Author
 */

/*
 * Additional License Information
 * Licensed under MIT
 */

#include <stdio.h>
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should include both blocks: lines 1-3 and 5-8
        assert collector.begin_copyright_lines == 8

    def test_only_copyright_no_code(self, tmp_path):
        """Test file containing only copyright comments"""
        code = """// Copyright (c) 2024 Test Author
// All rights reserved.
// Licensed under MIT License
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 3

    def test_multiline_then_single_line_copyright(self, tmp_path):
        """Test multiline comment block followed by single-line comments"""
        code = """/*
 * Copyright (c) 2024 Test Author
 */

// Additional license terms
// Licensed under MIT

#include <stdio.h>
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Multiline (1-3) + empty (4) + single-line (5-6)
        assert collector.begin_copyright_lines == 6

    def test_single_line_then_multiline_copyright(self, tmp_path):
        """Test single-line comments followed by multiline comment"""
        code = """// Copyright (c) 2024 Test Author

/*
 * Licensed under MIT License
 * Permission is hereby granted...
 */

#include <stdio.h>
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Single-line (1) + empty (2) + multiline (3-6)
        assert collector.begin_copyright_lines == 6

    def test_multiple_empty_lines_between_copyright_blocks(self, tmp_path):
        """Test copyright blocks separated by multiple empty lines"""
        code = """// Copyright (c) 2024 Test Author



// Licensed under MIT License
// All rights reserved

#include <stdio.h>
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # First block (1) + empty lines (2-4) + second block (5-6)
        assert collector.begin_copyright_lines == 6

    def test_copyright_with_code_example_in_comment(self, tmp_path):
        """Test copyright comment containing code examples (should still count)"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * 
 * Example usage:
 *   int x = 10;
 *   printf("%d", x);
 * 
 * Licensed under MIT
 */
#include <stdio.h>
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 9

    def test_shebang_followed_by_copyright(self, tmp_path):
        """Test shebang line followed by copyright (common in scripts)"""
        code = """#!/usr/bin/env python3
# Copyright (c) 2024 Test Author
# Licensed under MIT

def main():
    print("Hello")
"""
        test_file = tmp_path / "test.py"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Shebang is not a comment in Python files, but # comments are
        # The shebang line would be treated as a comment starting with #
        # Lines 1-3 should be counted
        assert collector.begin_copyright_lines == 3

    def test_very_long_copyright_block(self, tmp_path):
        """Test very long copyright block (BSD-style license)"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *    this list of conditions and the following disclaimer in the documentation
 *    and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
 * AND ANY EXPRESS OR IMPLIED WARRANTIES ARE DISCLAIMED.
 */

"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        assert collector.begin_copyright_lines == 16

    def test_multiline_copyright_no_trailing_empty_line(self, tmp_path):
        """Test multiline comment immediately followed by code (no empty line)"""
        code = """/*
 * Copyright (c) 2024 Test Author
 * Licensed under MIT
 */
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Should count lines 1-4 only
        assert collector.begin_copyright_lines == 4

    def test_copyright_in_middle_of_file(self, tmp_path):
        """Test that copyright not at beginning is not counted"""
        code = """#include <stdio.h>

// Copyright (c) 2024 Test Author
// This should not be counted

int main() {
    return 0;
}
"""
        test_file = tmp_path / "test.c"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file))
        # Copyright is not at the beginning, should return 0
        assert collector.begin_copyright_lines == 0


# =============================================================================
# Tests for Unsupported File Extensions
# =============================================================================
# These tests ensure that files with unrecognized extensions (e.g., .in files)
# can still be processed without crashing, and source code remains accessible.
# =============================================================================


class TestUnsupportedFileExtensions:
    """Test TraceCollector behavior with unsupported file extensions"""

    def test_in_file_extension_does_not_crash(self, tmp_path):
        """Test that .in files (autoconf templates) don't crash TraceCollector"""
        code = """/**
 * @file
 * compile-time version information for the XML library
 */

#define LIBXML_VERSION 20912
#define LIBXML_VERSION_STRING "20912"
"""
        test_file = tmp_path / "xmlversion.h.in"
        test_file.write_text(code)

        # Should not raise any exception
        collector = TraceCollector(str(test_file), external_instr=True)
        assert collector is not None

    def test_in_file_source_code_accessible(self, tmp_path):
        """Test that source code is still accessible for .in files"""
        code = """#define VERSION @VERSION@
#define PACKAGE "@PACKAGE@"

int main() {
    return 0;
}
"""
        test_file = tmp_path / "config.h.in"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file), external_instr=True)

        # Source code should be loaded and accessible
        assert collector.line2code is not None
        assert len(collector.line2code) == 6
        assert "#define VERSION @VERSION@" in collector.line2code[1]
        assert "int main() {" in collector.line2code[4]

    def test_in_file_no_ast_analyzer(self, tmp_path):
        """Test that AST analyzer is None for unsupported file extensions"""
        code = """#define FOO 1
int x = FOO;
"""
        test_file = tmp_path / "test.h.in"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file), external_instr=True)

        # AST analyzer should be None for unsupported languages
        assert collector._ast_analyzer is None
        assert collector._structural_info is None

    def test_unknown_extension_does_not_crash(self, tmp_path):
        """Test that completely unknown extensions don't crash"""
        code = """Some content here
Line 2
Line 3
"""
        test_file = tmp_path / "test.xyz123"
        test_file.write_text(code)

        # Should not raise any exception
        collector = TraceCollector(str(test_file), external_instr=True)
        assert collector is not None
        assert collector.line2code is not None
        assert len(collector.line2code) == 3

    def test_in_file_line_coverage_works(self, tmp_path):
        """Test that line-based coverage still works for .in files"""
        code = """#define A 1
#define B 2
#define C 3
"""
        test_file = tmp_path / "defs.h.in"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file), external_instr=True)

        # Line coverage should be initialized
        assert collector.real_line2cov is not None
        assert len(collector.real_line2cov) == 3
        # All lines should start with 0 coverage
        assert all(cov == 0 for cov in collector.real_line2cov.values())

    def test_language_is_none_for_in_files(self, tmp_path):
        """Test that language is None for .in files"""
        code = "#define TEST 1\n"
        test_file = tmp_path / "test.h.in"
        test_file.write_text(code)

        collector = TraceCollector(str(test_file), external_instr=True)
        assert collector.language is None

    def test_def_file_does_not_crash(self, tmp_path):
        """Test that .def files (definition files like dwarf2.def) don't crash"""
        code = """/* DWARF definitions */
DW_TAG(padding, 0x00)
DW_TAG(array_type, 0x01)
DW_TAG(class_type, 0x02)
"""
        test_file = tmp_path / "dwarf2.def"
        test_file.write_text(code)

        # Should not raise any exception
        collector = TraceCollector(str(test_file), external_instr=True)
        assert collector is not None
        assert collector.language is None
        assert collector._ast_analyzer is None
        # Source code should still be accessible
        assert len(collector.line2code) == 4
        assert "DW_TAG(padding, 0x00)" in collector.line2code[2]

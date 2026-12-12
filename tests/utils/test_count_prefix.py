import os
import tempfile
from pathlib import Path

from app.utils.utils import count_path_depth


def test_absolute_path_simple():
    """Test counting directory levels for a simple absolute path."""
    result = count_path_depth("/home/user/project")
    assert result == "3"


def test_absolute_path_deep():
    """Test counting directory levels for a deep absolute path."""
    result = count_path_depth("/a/b/c/d/e/f")
    assert result == "6"


def test_absolute_path_single_level():
    """Test counting directory levels for a single-level path."""
    result = count_path_depth("/usr")
    assert result == "1"


def test_absolute_path_with_trailing_slash():
    """Test that trailing slashes are handled correctly."""
    result = count_path_depth("/home/user/project/")
    assert result == "3"


def test_absolute_path_with_multiple_slashes():
    """Test that multiple consecutive slashes are normalized."""
    result = count_path_depth("/home//user///project")
    assert result == "3"


def test_absolute_path_with_dot():
    """Test that dot directories are resolved."""
    result = count_path_depth("/home/user/./project")
    assert result == "3"


def test_absolute_path_with_double_dot():
    """Test that parent directory references are resolved."""
    result = count_path_depth("/home/user/temp/../project")
    assert result == "3"


def test_relative_path_converted_to_absolute():
    """Test that relative paths are converted to absolute before counting."""
    # Get current working directory depth
    cwd = os.getcwd()
    cwd_depth = len(os.path.normpath(cwd).strip(os.sep).split(os.sep))

    # Test relative path - it should add to the current directory depth
    result = count_path_depth("relative/path")
    # The result should be cwd_depth + 2 (for "relative" and "path")
    assert result == str(cwd_depth + 2)


def test_relative_path_single_dir():
    """Test single directory relative path."""
    cwd = os.getcwd()
    cwd_depth = len(os.path.normpath(cwd).strip(os.sep).split(os.sep))

    result = count_path_depth("subdir")
    assert result == str(cwd_depth + 1)


def test_relative_path_with_parent_reference():
    """Test relative path with parent directory reference."""
    cwd = os.getcwd()
    cwd_depth = len(os.path.normpath(cwd).strip(os.sep).split(os.sep))

    result = count_path_depth("../sibling")
    # Goes up one level, then down to sibling
    assert result == str(cwd_depth)


def test_current_directory():
    """Test current directory reference."""
    cwd = os.getcwd()
    cwd_depth = len(os.path.normpath(cwd).strip(os.sep).split(os.sep))

    result = count_path_depth(".")
    assert result == str(cwd_depth)


def test_real_world_project_path():
    """Test with a realistic project path."""
    result = count_path_depth("/home/user/workspace/myproject")
    assert result == "4"


def test_tmp_directory():
    """Test with /tmp directory path."""
    result = count_path_depth("/tmp")
    assert result == "1"


def test_nested_build_directory():
    """Test with nested build directory structure."""
    result = count_path_depth("/home/user/project/build/debug/output")
    assert result == "6"


def test_path_with_special_chars():
    """Test path with special characters in directory names."""
    result = count_path_depth("/home/user/my-project_123/src")
    assert result == "4"


def test_consistency_absolute_vs_relative():
    """Test that relative path converts to same count as equivalent absolute path."""
    # Create a temporary directory to test with
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create a subdirectory structure
        test_path = Path(tmpdir) / "level1" / "level2"
        test_path.mkdir(parents=True, exist_ok=True)

        # Change to tmpdir
        original_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)

            # Count with absolute path
            absolute_count = count_path_depth(str(test_path))

            # Count with relative path
            relative_count = count_path_depth("level1/level2")

            # They should be the same
            assert absolute_count == relative_count

        finally:
            os.chdir(original_cwd)


def test_empty_relative_path():
    """Test empty string is treated as current directory."""
    cwd = os.getcwd()
    cwd_depth = len(os.path.normpath(cwd).strip(os.sep).split(os.sep))

    result = count_path_depth("")
    assert result == str(cwd_depth)


def test_root_directory():
    """Test root directory."""
    # Root directory after stripping separator becomes empty
    # But after abspath and normpath, "/" becomes normalized
    result = count_path_depth("/")
    # On Unix-like systems, "/" normalized and stripped should give empty string -> "0"
    # But abspath("/") still gives "/", so we need to check this carefully
    # After strip(os.sep), "/" becomes "", which should return "0"
    assert result == "0"


def test_gcov_use_case():
    """Test realistic use case for GCOV_PREFIX_STRIP."""
    # Simulating a typical project structure
    project_dir = "/home/user/workspace/myproject/src"
    result = count_path_depth(project_dir)
    # This would strip 5 levels: home, user, workspace, myproject, src
    assert result == "5"

    # This helps gcov relocate coverage files correctly
    # If GCOV_PREFIX=/tmp/coverage and GCOV_PREFIX_STRIP=5
    # then /home/user/workspace/myproject/src/main.c.gcda
    # becomes /tmp/coverage/main.c.gcda


def test_path_with_spaces():
    """Test path with spaces in directory names."""
    result = count_path_depth("/home/user/my project/src code")
    assert result == "4"


def test_path_with_unicode_characters():
    """Test path with Unicode characters."""
    result = count_path_depth("/home/用户/项目/源代码")
    assert result == "4"

    result = count_path_depth("/home/user/café/données")
    assert result == "4"


def test_path_with_quotes_in_name():
    """Test path with quotes in directory names."""
    result = count_path_depth("/home/user/my'project/src")
    assert result == "4"

    result = count_path_depth('/home/user/my"project/src')
    assert result == "4"


def test_path_with_multiple_special_chars():
    """Test path with multiple types of special characters."""
    result = count_path_depth("/home/user/my-project_v2.0/src (backup)/test")
    assert result == "5"


def test_path_with_escaped_chars_in_string():
    """Test path string containing escape sequences."""
    # Note: These are actual directory names, not escape sequences in the path
    result = count_path_depth("/home/user/project\\ntest/src")
    assert result == "4"


def test_path_with_brackets_and_symbols():
    """Test path with brackets and other symbols."""
    result = count_path_depth("/home/user/[project]/src@v1.0/{build}")
    assert result == "5"


def test_path_with_dots_in_directory_name():
    """Test path with dots as part of directory names."""
    result = count_path_depth("/home/user/project.v1.0/src.old")
    assert result == "4"


def test_path_with_actual_filesystem_special_chars():
    """Test path with special characters that are valid in filesystem."""
    # Create a temporary directory with special characters
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create directories with special characters that are valid in Unix filesystems
        special_dir = Path(tmpdir) / "my dir" / "sub_dir-2" / "test.folder"
        special_dir.mkdir(parents=True, exist_ok=True)

        result = count_path_depth(str(special_dir))

        # Count the depth: tmpdir components + 3 (my dir, sub_dir-2, test.folder)
        tmpdir_depth = len(os.path.normpath(tmpdir).strip(os.sep).split(os.sep))
        expected_depth = tmpdir_depth + 3

        assert result == str(expected_depth)


def test_path_with_leading_spaces_treated_as_relative():
    """Test path with leading/trailing spaces is treated as relative path."""
    # Leading spaces make os.path.isabs() return False, so it's treated as relative
    # This tests the actual behavior: "  /home/user/project  " is a relative path!
    cwd = os.getcwd()
    cwd_depth = len(os.path.normpath(cwd).strip(os.sep).split(os.sep))

    result = count_path_depth("  /home/user/project  ")
    # This becomes: cwd + "  " + "home" + "user" + "project  "
    # So the depth is cwd_depth + 4
    assert result == str(cwd_depth + 4)

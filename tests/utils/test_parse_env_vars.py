from app.utils.utils import parse_env_vars_from_command


def test_simple_env_var():
    """Test parsing a single environment variable."""
    cmd = "BC_LINE_LENGTH=80 bc/bc < seed"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"BC_LINE_LENGTH": "80"}
    assert remaining == "bc/bc < seed"


def test_multiple_env_vars():
    """Test parsing multiple environment variables."""
    cmd = "ENV1=value1 ENV2=value2 ENV3=value3 program --arg"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"ENV1": "value1", "ENV2": "value2", "ENV3": "value3"}
    assert remaining == "program --arg"


def test_env_var_with_double_quotes():
    """Test parsing environment variable with double-quoted value."""
    cmd = 'PATH="/usr/local/bin:/usr/bin" program'
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"PATH": "/usr/local/bin:/usr/bin"}
    assert remaining == "program"


def test_env_var_with_single_quotes():
    """Test parsing environment variable with single-quoted value."""
    cmd = "MY_VAR='hello world' cmd --arg"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"MY_VAR": "hello world"}
    assert remaining == "cmd --arg"


def test_mixed_quotes():
    """Test parsing multiple environment variables with mixed quotes."""
    cmd = "A=1 B=\"value with spaces\" C='another value' D=simple ./program"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {
        "A": "1",
        "B": "value with spaces",
        "C": "another value",
        "D": "simple",
    }
    assert remaining == "./program"


def test_no_env_vars():
    """Test command without environment variables."""
    cmd = "program without env"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {}
    assert remaining == "program without env"


def test_command_with_redirection():
    """Test command with input/output redirection."""
    cmd = "ENV=value program < input > output"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"ENV": "value"}
    assert remaining == "program < input > output"


def test_command_with_pipe():
    """Test command with pipe."""
    cmd = "ENV1=val1 cat file | ENV2=val2 grep pattern"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    # Only env vars at the beginning are extracted
    assert env_vars == {"ENV1": "val1"}
    assert remaining == "cat file | ENV2=val2 grep pattern"


def test_env_var_with_path():
    """Test environment variable with path value."""
    cmd = "LD_LIBRARY_PATH=/usr/lib:/usr/local/lib ./program"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"LD_LIBRARY_PATH": "/usr/lib:/usr/local/lib"}
    assert remaining == "./program"


def test_env_var_with_underscore():
    """Test environment variable names with underscores."""
    cmd = "_VAR1=a MY_VAR_2=b MY_VAR_NAME_3=c program"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"_VAR1": "a", "MY_VAR_2": "b", "MY_VAR_NAME_3": "c"}
    assert remaining == "program"


def test_env_var_starting_with_number_invalid():
    """Test that environment variable names cannot start with a number."""
    cmd = "123VAR=value program"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    # Should not parse 123VAR as a valid env var
    assert env_vars == {}
    assert remaining == "123VAR=value program"


def test_empty_string():
    """Test parsing empty string."""
    cmd = ""
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {}
    assert remaining == ""


def test_only_env_vars():
    """Test string with only environment variables, no command."""
    cmd = "ENV1=val1 ENV2=val2"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"ENV1": "val1", "ENV2": "val2"}
    assert remaining == ""


def test_whitespace_handling():
    """Test proper handling of whitespace."""
    cmd = "  ENV1=val1   ENV2=val2    program   --arg  "
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"ENV1": "val1", "ENV2": "val2"}
    assert remaining == "program   --arg"


def test_env_var_with_equals_in_value():
    """Test environment variable value containing equals sign."""
    cmd = 'CONFIG="key1=value1,key2=value2" program'
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"CONFIG": "key1=value1,key2=value2"}
    assert remaining == "program"


def test_complex_real_world_example():
    """Test complex real-world command."""
    cmd = 'BC_LINE_LENGTH=80 LD_PRELOAD="libasan.so.6" PATH=/usr/bin:/bin bc/bc < seed'
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {
        "BC_LINE_LENGTH": "80",
        "LD_PRELOAD": "libasan.so.6",
        "PATH": "/usr/bin:/bin",
    }
    assert remaining == "bc/bc < seed"


def test_env_var_with_special_chars_in_value():
    """Test environment variable value with special characters."""
    cmd = "FLAGS='-O2 -Wall -Werror' gcc main.c"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"FLAGS": "-O2 -Wall -Werror"}
    assert remaining == "gcc main.c"


def test_command_line_flag_not_parsed_as_env():
    """Test that command-line flags are not parsed as environment variables."""
    cmd = "program --option=value"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    # --option=value should not be parsed as env var because it starts with --
    assert env_vars == {}
    assert remaining == "program --option=value"


def test_env_var_empty_value():
    """Test environment variable with empty value."""
    cmd = 'EMPTY="" program'
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"EMPTY": ""}
    assert remaining == "program"


def test_multiple_spaces_between_env_and_cmd():
    """Test multiple spaces between environment variables and command."""
    cmd = "ENV=value     program"
    env_vars, remaining = parse_env_vars_from_command(cmd)
    assert env_vars == {"ENV": "value"}
    assert remaining == "program"

import json
import os
import tempfile

import pytest

from app.agents.tools.afl_runner import AflRunner


@pytest.fixture
def temp_config_dir():
    """Create a temporary directory for test configs and files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create necessary directories
        afl_root = os.path.join(tmpdir, "afl_root")
        os.makedirs(afl_root)

        yield tmpdir, afl_root


@pytest.fixture
def create_config_file(temp_config_dir):
    """Factory fixture to create config files with custom env vars."""
    tmpdir, afl_root = temp_config_dir

    def _create_config(afl_env_vars=None):
        config = {
            "afl_fuzz_command": "afl-fuzz",
            "afl_cov_command": "afl-cov",
            "afl_root": afl_root,
        }
        if afl_env_vars:
            config["afl_env_vars"] = afl_env_vars

        config_path = os.path.join(tmpdir, "afl_config.json")
        with open(config_path, "w") as f:
            json.dump(config, f)

        return config_path

    return _create_config


def test_no_env_vars(create_config_file):
    """Test when there are no environment variables at all."""
    config_path = create_config_file()
    runner = AflRunner(config_path)

    # Build command without env vars
    runner.set_target_program_cmd("./program < seed")

    # Should work fine - no conflicts
    env = runner._merge_env_vars(os.environ.copy())
    assert env is not None


def test_only_config_env_vars(create_config_file):
    """Test when only config has environment variables."""
    config_path = create_config_file(afl_env_vars={"VAR1": "value1", "VAR2": "value2"})
    runner = AflRunner(config_path)

    # Build command without env vars
    runner.set_target_program_cmd("./program < seed")

    # Should work fine - no conflicts
    env = runner._merge_env_vars(os.environ.copy())
    assert "VAR1" in env
    assert env["VAR1"] == "value1"
    assert "VAR2" in env
    assert env["VAR2"] == "value2"


def test_only_command_env_vars(create_config_file):
    """Test when only command has environment variables."""
    config_path = create_config_file()
    runner = AflRunner(config_path)

    # Build command with env vars
    runner.set_target_program_cmd("VAR1=value1 VAR2=value2 ./program < seed")

    # Should work fine - no conflicts
    env = runner._merge_env_vars(os.environ.copy())
    assert "VAR1" in env
    assert env["VAR1"] == "value1"
    assert "VAR2" in env
    assert env["VAR2"] == "value2"


def test_no_conflict_different_keys(create_config_file):
    """Test when config and command have different environment variable keys."""
    config_path = create_config_file(afl_env_vars={"CONFIG_VAR": "config_value"})
    runner = AflRunner(config_path)

    # Build command with different env var
    runner.set_target_program_cmd("COMMAND_VAR=command_value ./program < seed")

    # Should work fine - no conflicts
    env = runner._merge_env_vars(os.environ.copy())
    assert "CONFIG_VAR" in env
    assert env["CONFIG_VAR"] == "config_value"
    assert "COMMAND_VAR" in env
    assert env["COMMAND_VAR"] == "command_value"


def test_no_conflict_same_key_same_value(create_config_file):
    """Test when config and command have same key with same value (not a conflict)."""
    config_path = create_config_file(afl_env_vars={"VAR": "same_value"})
    runner = AflRunner(config_path)

    # Build command with same env var and same value
    runner.set_target_program_cmd("VAR=same_value ./program < seed")

    # Should work fine - same value is not a conflict
    env = runner._merge_env_vars(os.environ.copy())
    assert "VAR" in env
    assert env["VAR"] == "same_value"


def test_conflict_same_key_different_value(create_config_file):
    """Test when config and command have same key with different values (conflict)."""
    config_path = create_config_file(afl_env_vars={"VAR": "config_value"})
    runner = AflRunner(config_path)

    # Build command with same env var but different value
    runner.set_target_program_cmd("VAR=command_value ./program < seed")

    # Test 1: _merge_env_vars should raise ValueError directly
    with pytest.raises(ValueError) as excinfo:
        runner._merge_env_vars(os.environ.copy())

    error_msg = str(excinfo.value)
    assert "VAR" in error_msg
    assert "AFL config='config_value'" in error_msg
    assert "target program command='command_value'" in error_msg


def test_conflict_multiple_vars(create_config_file):
    """Test when there are multiple conflicting environment variables."""
    config_path = create_config_file(
        afl_env_vars={
            "VAR1": "config1",
            "VAR2": "config2",
            "VAR3": "same",  # This one is the same
        }
    )
    runner = AflRunner(config_path)

    # Build command with conflicting values for VAR1 and VAR2
    runner.set_target_program_cmd(
        "VAR1=command1 VAR2=command2 VAR3=same ./program < seed"
    )

    # Test 1: _merge_env_vars should raise ValueError directly
    with pytest.raises(ValueError) as excinfo:
        runner._merge_env_vars(os.environ.copy())

    error_msg = str(excinfo.value)
    assert "VAR1" in error_msg
    assert "VAR2" in error_msg
    # VAR3 should not be in the error message (same value)
    assert (
        "VAR3" not in error_msg
        or "same" not in error_msg.split("VAR3")[1].split("\n")[0]
    )


def test_conflict_with_spaces_in_values(create_config_file):
    """Test conflict detection with values containing spaces."""
    config_path = create_config_file(afl_env_vars={"PATH": "/usr/bin:/bin"})
    runner = AflRunner(config_path)

    # Build command with different PATH value
    runner.set_target_program_cmd('PATH="/usr/local/bin:/usr/bin" ./program < seed')

    # Test 1: _merge_env_vars should raise ValueError directly
    with pytest.raises(ValueError) as excinfo:
        runner._merge_env_vars(os.environ.copy())

    error_msg = str(excinfo.value)
    assert "PATH" in error_msg
    assert "/usr/bin:/bin" in error_msg
    assert "/usr/local/bin:/usr/bin" in error_msg


def test_real_world_bc_example_no_conflict(create_config_file):
    """Test real-world BC example without conflict."""
    config_path = create_config_file()
    runner = AflRunner(config_path)

    # Build command with BC_LINE_LENGTH
    runner.set_target_program_cmd("BC_LINE_LENGTH=80 bc/bc < seed")

    # Should work fine - no conflicts
    env = runner._merge_env_vars(os.environ.copy())
    assert "BC_LINE_LENGTH" in env
    assert env["BC_LINE_LENGTH"] == "80"


def test_real_world_bc_example_with_conflict(create_config_file):
    """Test real-world BC example with conflict."""
    config_path = create_config_file(afl_env_vars={"BC_LINE_LENGTH": "100"})
    runner = AflRunner(config_path)

    # Build command with different BC_LINE_LENGTH
    runner.set_target_program_cmd("BC_LINE_LENGTH=80 bc/bc < seed")

    # Test 1: _merge_env_vars should raise ValueError directly
    with pytest.raises(ValueError) as excinfo:
        runner._merge_env_vars(os.environ.copy())

    error_msg = str(excinfo.value)
    assert "BC_LINE_LENGTH" in error_msg
    assert "AFL config='100'" in error_msg
    assert "target program command='80'" in error_msg

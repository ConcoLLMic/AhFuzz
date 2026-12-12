import tempfile
from pathlib import Path

import pytest

from app.commands.replay import load_afl_seeds


@pytest.fixture
def create_afl_dir():
    """Create a temporary AFL directory structure with fuzzer_setup and cmdline files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        output_dir = Path(tmpdir) / "output"
        afl_dir = output_dir / "afl_dir"

        # Create fuzzer directory structure
        fuzzer_dir = afl_dir / "0" / "default"
        queue_dir = fuzzer_dir / "queue"
        queue_dir.mkdir(parents=True)

        yield output_dir, fuzzer_dir, queue_dir


def test_load_env_vars_from_fuzzer_setup(create_afl_dir):
    """Test loading environment variables from fuzzer_setup file."""
    output_dir, fuzzer_dir, queue_dir = create_afl_dir

    # Create fuzzer_setup file with environment variables
    fuzzer_setup_content = """# environment variables:
AFL_AUTORESUME=1
BC_LINE_LENGTH=80
AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1
AFL_SKIP_CPUFREQ=1
# command line:
'afl-fuzz' '-i' 'seeds' '-o' 'output' '--' 'bc/bc'
"""
    with open(fuzzer_dir / "fuzzer_setup", "w") as f:
        f.write(fuzzer_setup_content)

    # Create cmdline file
    with open(fuzzer_dir / "cmdline", "w") as f:
        f.write("bc/bc\n")

    # Create a test seed file
    seed_file = queue_dir / "id:000000,src:000000"
    with open(seed_file, "wb") as f:
        f.write(b"test_input")

    # Load AFL seeds
    afl_seeds = load_afl_seeds(str(output_dir))

    # Verify
    assert len(afl_seeds) == 1
    seed = afl_seeds[0]

    # Check environment variables are loaded from fuzzer_setup
    assert seed.env_vars is not None
    assert "BC_LINE_LENGTH" in seed.env_vars
    assert seed.env_vars["BC_LINE_LENGTH"] == "80"
    assert "AFL_AUTORESUME" in seed.env_vars
    assert seed.env_vars["AFL_AUTORESUME"] == "1"
    assert "AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES" in seed.env_vars
    assert "AFL_SKIP_CPUFREQ" in seed.env_vars

    # Check exec_cmd is loaded from cmdline
    assert seed.exec_cmd == "bc/bc < seed"  # stdin input


def test_load_without_fuzzer_setup(create_afl_dir):
    """Test loading when fuzzer_setup file doesn't exist (fallback)."""
    output_dir, fuzzer_dir, queue_dir = create_afl_dir

    # Create cmdline file only (no fuzzer_setup)
    with open(fuzzer_dir / "cmdline", "w") as f:
        f.write("bc/bc\n")

    # Create a test seed file
    seed_file = queue_dir / "id:000000,src:000000"
    with open(seed_file, "wb") as f:
        f.write(b"test_input")

    # Load AFL seeds
    afl_seeds = load_afl_seeds(str(output_dir))

    # Verify
    assert len(afl_seeds) == 1
    seed = afl_seeds[0]

    # Should have empty env_vars when fuzzer_setup doesn't exist
    assert seed.env_vars == {}
    assert seed.exec_cmd == "bc/bc < seed"


def test_load_with_file_input(create_afl_dir):
    """Test loading AFL seeds with @@ (file input) placeholder."""
    output_dir, fuzzer_dir, queue_dir = create_afl_dir

    # Create fuzzer_setup with env vars
    fuzzer_setup_content = """# environment variables:
LD_PRELOAD=/path/to/lib.so
# command line:
'afl-fuzz' '-i' 'seeds' '-o' 'output' '--' './program' '@@'
"""
    with open(fuzzer_dir / "fuzzer_setup", "w") as f:
        f.write(fuzzer_setup_content)

    # Create cmdline file with @@ placeholder
    with open(fuzzer_dir / "cmdline", "w") as f:
        f.write("./program\n@@\n")

    # Create a test seed file
    seed_file = queue_dir / "id:000000,src:000000"
    with open(seed_file, "wb") as f:
        f.write(b"test_input")

    # Load AFL seeds
    afl_seeds = load_afl_seeds(str(output_dir))

    # Verify
    assert len(afl_seeds) == 1
    seed = afl_seeds[0]

    # Check environment variables
    assert "LD_PRELOAD" in seed.env_vars
    assert seed.env_vars["LD_PRELOAD"] == "/path/to/lib.so"

    # Check exec_cmd replaces @@ with seed
    assert seed.exec_cmd == "./program seed"


def test_load_empty_env_section(create_afl_dir):
    """Test loading when environment variables section is empty."""
    output_dir, fuzzer_dir, queue_dir = create_afl_dir

    # Create fuzzer_setup with empty env section
    fuzzer_setup_content = """# environment variables:
# command line:
'afl-fuzz' '-i' 'seeds' '-o' 'output' '--' 'bc/bc'
"""
    with open(fuzzer_dir / "fuzzer_setup", "w") as f:
        f.write(fuzzer_setup_content)

    # Create cmdline file
    with open(fuzzer_dir / "cmdline", "w") as f:
        f.write("bc/bc\n")

    # Create a test seed file
    seed_file = queue_dir / "id:000000,src:000000"
    with open(seed_file, "wb") as f:
        f.write(b"test_input")

    # Load AFL seeds
    afl_seeds = load_afl_seeds(str(output_dir))

    # Verify
    assert len(afl_seeds) == 1
    assert afl_seeds[0].env_vars == {}
    assert afl_seeds[0].exec_cmd == "bc/bc < seed"


def test_load_multiple_seeds_same_env(create_afl_dir):
    """Test that multiple seeds from same fuzzer share the same env_vars."""
    output_dir, fuzzer_dir, queue_dir = create_afl_dir

    # Create fuzzer_setup
    fuzzer_setup_content = """# environment variables:
BC_LINE_LENGTH=80
# command line:
'afl-fuzz' '--' 'bc/bc'
"""
    with open(fuzzer_dir / "fuzzer_setup", "w") as f:
        f.write(fuzzer_setup_content)

    # Create cmdline file
    with open(fuzzer_dir / "cmdline", "w") as f:
        f.write("bc/bc\n")

    # Create multiple seed files
    for i in range(3):
        seed_file = queue_dir / f"id:{i:06d},src:000000"
        with open(seed_file, "wb") as f:
            f.write(f"test_input_{i}".encode())

    # Load AFL seeds
    afl_seeds = load_afl_seeds(str(output_dir))

    # Verify all seeds have the same env_vars
    assert len(afl_seeds) == 3
    for seed in afl_seeds:
        assert seed.env_vars == {"BC_LINE_LENGTH": "80"}
        assert seed.exec_cmd == "bc/bc < seed"

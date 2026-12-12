"""
AFL-related utility functions.

This module contains common utility functions for AFL configuration loading,
environment variable merging, and command normalization.
"""

import json
import os
import re

from loguru import logger

from app.utils.utils import parse_env_vars_from_command


def merge_env_vars(
    base_env: dict[str, str],
    config_env_vars: dict[str, str],
    cmd_env_vars: dict[str, str],
) -> dict[str, str]:
    """
    Merge environment variables from AFL config and target program command, detecting conflicts.

    Process:
    1. Check for conflicts between config_env and command_env
    2. If conflicts exist, raise ValueError (early exit). If no conflicts, merge config_env and command_env
    3. Apply merged env to base_env (merged env has higher priority)
    4. Warn if overriding existing base_env values

    Args:
        base_env: Base environment to start with (usually os.environ.copy())
        config_env_vars: Environment variables from AFL config file
        cmd_env_vars: Environment variables extracted from target command

    Returns:
        Merged environment dictionary

    Raises:
        ValueError: If there are conflicting environment variables between config and command
    """
    if config_env_vars:
        logger.debug(
            f"Applying environment variables from AFL config: {config_env_vars}"
        )
    if cmd_env_vars:
        logger.info(
            f"Applying environment variables from target program command: {cmd_env_vars}"
        )

    # Step 1: Check for conflicts between AFL config and target program command
    conflicts = []
    for key in config_env_vars:
        if key in cmd_env_vars and config_env_vars[key] != cmd_env_vars[key]:
            conflicts.append(
                f"  {key}: AFL config='{config_env_vars[key]}' vs target program command='{cmd_env_vars[key]}'"
            )

    if conflicts:
        error_msg = "Environment variable conflict detected:\n" + "\n".join(conflicts)
        raise ValueError(error_msg)

    # Step 2: Merge config and command env
    merged_env = {}
    merged_env.update(config_env_vars)
    merged_env.update(cmd_env_vars)

    # Step 3: Check what will be overridden in base_env and warn
    overridden = []
    for key, value in merged_env.items():
        if key in base_env and base_env[key] != value:
            overridden.append(f"  {key}: '{base_env[key]}' -> '{value}'")

    if overridden:
        logger.warning(
            "Overriding existing environment variables:\n" + "\n".join(overridden)
        )

    # Step 4: Apply merged env to base env
    result = base_env.copy()
    result.update(merged_env)
    return result


def load_afl_config(config_path: str) -> dict:
    """
    Load AFL configuration from JSON file.

    Args:
        config_path: Path to AFL config JSON file

    Returns:
        Configuration dictionary with resolved paths

    Raises:
        FileNotFoundError: If config file or required paths don't exist
        ValueError: If JSON is invalid or required fields are missing
    """
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"AFL config file not found: {config_path}")

    try:
        with open(config_path) as f:
            config = json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in AFL config file: {e}")

    # Validate all required fields
    required_fields = ["afl_fuzz_command", "afl_cov_command", "afl_root"]
    missing_fields = [field for field in required_fields if field not in config]
    if missing_fields:
        raise ValueError(
            f"Required fields missing in AFL config: {', '.join(missing_fields)}"
        )

    # Resolve afl_fuzz_command path to absolute if it's not a simple command name
    if "/" in config["afl_fuzz_command"]:
        if not os.path.isabs(config["afl_fuzz_command"]):
            config["afl_fuzz_command"] = os.path.abspath(config["afl_fuzz_command"])
        # Validate file exists for paths
        if not os.path.isfile(config["afl_fuzz_command"]):
            raise FileNotFoundError(
                f"AFL fuzz command not found: {config['afl_fuzz_command']}"
            )

    # Resolve afl_cov_command path to absolute if it's not a simple command name
    if "/" in config["afl_cov_command"]:
        if not os.path.isabs(config["afl_cov_command"]):
            config["afl_cov_command"] = os.path.abspath(config["afl_cov_command"])
        # Validate file exists for paths
        if not os.path.isfile(config["afl_cov_command"]):
            raise FileNotFoundError(
                f"AFL cov command not found: {config['afl_cov_command']}"
            )

    # Resolve afl_root and validate it
    if not os.path.isabs(config["afl_root"]):
        config["afl_root"] = os.path.abspath(config["afl_root"])

    if not os.path.isdir(config["afl_root"]):
        raise FileNotFoundError(f"AFL root directory not found: {config['afl_root']}")

    return config


def normalize_cmd_for_afl(raw_cmd: str) -> tuple[dict[str, str], str]:
    """
    Normalize execution command for AFL fuzzing.

    Extracts environment variables, handles stdin redirection, and replaces 'seed' with '@@'.

    Args:
        raw_cmd: Raw execution command (e.g., "BC_LINE_LENGTH=80 bc/bc < seed")

    Returns:
        Tuple of (env_vars dict, normalized command for AFL)
    """
    assert raw_cmd is not None and raw_cmd != ""

    cmd = raw_cmd.strip()

    # First, extract environment variables from command
    env_vars, cmd = parse_env_vars_from_command(cmd)

    # Check for stdin redirection patterns:
    # - "< seed" (standard stdin redirect)
    # - "0< seed" (explicit fd 0 redirect)
    # - "cat seed |" (pipe from cat)
    stdin_patterns = [
        r"<\s*seed\b",  # < seed or <seed
        r"0<\s*seed\b",  # 0< seed or 0<seed
        r"\bcat\s+seed\s*\|",  # cat seed |
    ]

    uses_stdin = False
    for pattern in stdin_patterns:
        if re.search(pattern, cmd):
            cmd = re.sub(pattern, "", cmd)
            uses_stdin = True
            break

    if uses_stdin:
        return env_vars, cmd.strip()
    else:
        return env_vars, re.sub(r"\bseed\b", "@@", cmd).strip()

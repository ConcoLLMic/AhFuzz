import os
import subprocess
import subprocess as sp
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from loguru import logger

from app.agents.states import TestcaseState
from app.agents.testcase import TestCase, TestCaseManager
from app.model.common import Usage
from app.utils.utils import get_project_dir, run_target, update_project_dir


@dataclass
class AFLSeed:
    """Represents an AFL seed file"""

    seed_id: str  # e.g., "afl_0_000001"
    fuzzer_id: int
    file_path: Path
    creation_time: float
    exec_cmd: str
    seed_content: bytes
    env_vars: dict[
        str, str
    ]  # Environment variables essentially to execute the target program


def load_afl_seeds(out_dir: str) -> list[AFLSeed]:
    """
    Load AFL seeds from afl_dir subdirectories

    Args:
        out_dir: output directory containing afl_dir

    Returns:
        List of AFLSeed objects
    """
    afl_seeds = []
    afl_dir = Path(out_dir) / "afl_dir"

    if not afl_dir.exists():
        logger.info("No afl_dir found, skipping AFL seeds")
        return afl_seeds

    # Get all fuzzer directories
    fuzzer_dirs = sorted(
        [d for d in afl_dir.iterdir() if d.is_dir() and d.name.isdigit()],
        key=lambda x: int(x.name),
    )

    for fuzzer_dir in fuzzer_dirs:
        fuzzer_id = int(fuzzer_dir.name)
        fuzzer_setup_file = fuzzer_dir / "default" / "fuzzer_setup"
        cmdline_file = fuzzer_dir / "default" / "cmdline"
        queue_dir = fuzzer_dir / "default" / "queue"

        if not cmdline_file.exists():
            logger.error(f"No cmdline file found for fuzzer {fuzzer_id}, skipping")
            continue

        if not queue_dir.exists():
            logger.error(f"No queue directory found for fuzzer {fuzzer_id}, skipping")
            continue

        # Read environment variables from fuzzer_setup file (if exists)
        env_vars = {}
        if fuzzer_setup_file.exists():
            with open(fuzzer_setup_file) as f:
                in_env_section = False
                for line in f:
                    line = line.strip()
                    if line == "# environment variables:":
                        in_env_section = True
                        continue
                    elif line.startswith("# command line:"):
                        in_env_section = False
                        break
                    elif in_env_section and line and "=" in line:
                        # Parse environment variable (format: KEY=VALUE)
                        key, value = line.split("=", 1)
                        env_vars[key] = value

            if env_vars:
                logger.info(
                    f"AFL fuzzer {fuzzer_id}: loaded env vars from fuzzer_setup: {','.join(f'{key}={value}' for key, value in env_vars.items())}"
                )
        else:
            logger.warning(
                f"No fuzzer_setup file found for fuzzer {fuzzer_id}, directly executing the command without additional environment settings"
            )

        # Read cmdline (command and arguments, one per line)
        with open(cmdline_file) as f:
            cmdline_parts = [line.strip() for line in f.readlines() if line.strip()]

        exec_cmd = " ".join(cmdline_parts)
        # AFL uses @@ as placeholder for input file
        if "@@" in exec_cmd:
            exec_cmd = exec_cmd.replace("@@", "seed")
        else:
            # If no @@, assume stdin input
            exec_cmd = f"{exec_cmd} < seed"

        logger.info(f"AFL fuzzer {fuzzer_id}: exec_cmd = {exec_cmd}")

        # Load all queue files
        queue_files = [
            f for f in queue_dir.iterdir() if f.is_file() and f.name.startswith("id:")
        ]

        for queue_file in queue_files:
            try:
                # Read seed content as binary
                with open(queue_file, "rb") as f:
                    seed_content = f.read()

                # Get file creation time
                creation_time = queue_file.stat().st_ctime

                # Extract id from filename (e.g., "id:000001,...")
                file_id = queue_file.name.split(",")[0].split(":")[1]
                seed_id = f"{fuzzer_id}:{file_id}"

                afl_seeds.append(
                    AFLSeed(
                        seed_id=seed_id,
                        fuzzer_id=fuzzer_id,
                        file_path=queue_file,
                        creation_time=creation_time,
                        exec_cmd=exec_cmd,
                        seed_content=seed_content,
                        env_vars=env_vars,
                    )
                )
            except Exception as e:
                logger.warning(f"Failed to load AFL seed {queue_file}: {e}")
                continue

        logger.info(f"Loaded {len(queue_files)} AFL seeds from fuzzer {fuzzer_id}")

    logger.info(f"Total AFL seeds loaded: {len(afl_seeds)}")
    return afl_seeds


def run_coverage_script(
    cov_script: str,
    file_path: str | None = None,
    line: int | None = None,
    line_content: str | None = None,
) -> tuple[float, int, float, int, int]:
    """
    Run the coverage script and parse its output

    Args:
        cov_script: path to the coverage script

    Returns:
        Tuple of (line_percentage, line_absolute, branch_percentage, branch_absolute, covered_times_of_line)
    """
    try:
        logger.debug(
            f"Running coverage script with args: {cov_script} {file_path} {line} {line_content}"
        )
        # get the absolute path and directory of the script
        script_abs_path = os.path.abspath(cov_script)

        if file_path is not None and line is not None and line_content is not None:

            assert line_content.strip()

            try:
                real_file_path = str(
                    Path(file_path).relative_to(Path(get_project_dir()))
                )
                logger.debug(
                    f"File path has been converted to relative path: '{real_file_path}' (from '{file_path}') when querying coverage script"
                )
            except Exception:
                real_file_path = file_path

            command = [
                "bash",
                script_abs_path,
                real_file_path,
                str(line),
                str(line_content.strip()),  # ensure not empty line
            ]  # use the absolute path
        else:
            command = ["bash", script_abs_path]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            cwd=get_project_dir(),  # set the working directory to the project directory
        )

        if result.returncode != 0:
            raise RuntimeError(f"Coverage script run failed: {result.stderr}")

        # Parse the output which should be in format: l_per,l_abs,b_per,b_abs,covered_times_of_line
        l_per, l_abs, b_per, b_abs, covered_times_of_line = map(
            float, result.stdout.strip().split(",")
        )
        return l_per, int(l_abs), b_per, int(b_abs), int(covered_times_of_line)
    except Exception as e:
        raise RuntimeError(f"Failed to run coverage script, error: {e}.")


def replay_test_case(
    out_dir: str,
    project_dir: str,
    timeout,
    output_file: str,
    cov_script: str | None = None,
):
    """
    Replay test cases from both the symbolic queue and AFL seeds

    This function replays seeds in chronological order based on their creation time.
    It handles:
    - Symbolic testcases from the queue directory
    - AFL seeds from afl_dir/<fuzzer_id>/default/queue directories

    Each AFL campaign (in numbered subdirectories) uses its own execution command
    from the cmdline file. All seeds are executed in order of file creation time,
    and coverage is collected if a coverage script is provided.

    Args:
        out_dir: output directory that contains the test cases for replay
                (should contain 'queue' and/or 'afl_dir' subdirectories)
        project_dir: project directory where the target program (with coverage instrumentation) is located
        timeout: under-test-program execution timeout in seconds
        output_file: path to save coverage data (CSV format)
        cov_script: path to the coverage script that outputs coverage data
    """

    # set the project directory
    update_project_dir(project_dir)

    # create an temporary directory using tempfile, and delete it after the function is finished any way
    with tempfile.TemporaryDirectory() as temp_dir:
        testcase_manager: TestCaseManager = TestCaseManager(temp_dir)

        testcase_manager.load_testcases(out_dir)

        logger.info(f"Ready to replay {testcase_manager.next_testcase_id} test cases")

        # Load AFL seeds
        afl_seeds = load_afl_seeds(out_dir)

        headers = [
            "Time",
            "id",
            "type",
            "cost",
            "crashes",
            "hangs",
            "internal_target_reached",
        ]

        if cov_script:
            headers.extend(["l_per", "l_abs", "b_per", "b_abs"])
            # Reset coverage for collection
            sp.run(f"find {project_dir} -name '*.gcda' -delete", shell=True)

        with open(output_file, "w") as f:
            f.write(",".join(headers) + "\n")

        crash_or_hang_tc_ids = []
        crash_cnt = 0
        hang_cnt = 0

        total_usage: Usage = Usage()

        # Collect all valid testcases
        valid_testcases = []
        for testcase_id in range(0, testcase_manager.next_testcase_id):
            testcase: TestCase | None = testcase_manager.get_testcase(testcase_id)

            if testcase is None:
                logger.warning(f"Test case #{testcase_id} not found, skipping...")
                continue

            if (testcase.current_state != TestcaseState.FINISHED) and (
                testcase.exec_cmd is None or testcase.seed_file_code is None
            ):
                logger.info(
                    f"Test case #{testcase_id} has not finished and is incomplete, skipping..."
                )
                continue

            valid_testcases.append((testcase_id, testcase))

        # Sort testcases by time_taken (Since some testcases are generated in parallel, maybe one testcase with higher id is generated earlier)
        valid_testcases.sort(key=lambda x: (x[1].time_taken, x[0]))

        # Get the reference time from the first symbolic testcase
        # AFL seeds will have their time_taken calculated relative to this
        if not valid_testcases:
            logger.error("No valid symbolic testcases found")
            exit(1)

        # Get the first testcase (should be id:000000)
        first_testcase_id, first_testcase = valid_testcases[0]
        assert first_testcase_id == 0

        # Parse create_time string to timestamp
        create_time_str = first_testcase.create_time
        # Format: '2025-11-28 13:53:11.900'
        create_time_dt = datetime.strptime(create_time_str, "%Y-%m-%d %H:%M:%S.%f")
        start_time = create_time_dt.timestamp()

        logger.info(f"Testing start time: {create_time_str} (timestamp: {start_time})")

        # Create unified list of seeds with their relative times
        # Format: (seed_type, time_taken, seed_id, seed_object)
        all_seeds = []

        # Add symbolic testcases
        for testcase_id, testcase in valid_testcases:
            all_seeds.append(("symbolic", testcase.time_taken, testcase_id, testcase))

        # Add AFL seeds
        for afl_seed in afl_seeds:
            relative_time = afl_seed.creation_time - start_time
            assert relative_time >= 0, "AFL seed created before the testing starts"
            all_seeds.append(("afl", relative_time, afl_seed.seed_id, afl_seed))

        # Sort all seeds by relative time
        all_seeds.sort(key=lambda x: (x[1], x[2]))

        logger.info(
            f"Total seeds to replay: {len(all_seeds)} ({len(valid_testcases)} symbolic + {len(afl_seeds)} AFL)"
        )

        # Relative time of the last added record
        last_record_time = -1

        # Process seeds in sorted order
        for seed_type, time_taken, seed_id, seed_obj in all_seeds:

            if seed_type == "symbolic":
                testcase = seed_obj
                testcase_id = seed_id
                assert isinstance(testcase, TestCase)

                logger.info(
                    f"--- Test case #{testcase_id} (symbolic): replay started ---"
                )

                l_per, l_abs, b_per, b_abs = 0, 0, 0, 0

                if testcase.usage:
                    total_usage += testcase.usage["TOTAL"]
                else:
                    logger.info(f"Test case #{testcase_id} has no usage, skipping...")

                if testcase.exec_cmd is None or testcase.seed_file_code is None:
                    assert not testcase.is_crash_or_hang()
                    assert not testcase.is_valuable()
                    assert not testcase.is_satisfiable
                    logger.info(
                        f"Test case #{testcase_id} is not satisfiable and is incomplete, skipping..."
                    )
                else:

                    result = run_target(
                        execution_command=testcase.exec_cmd,
                        seed_generator=testcase.seed_file_code,
                        timeout=timeout,
                        enable_sanitizer_env=True,
                        save_seed_file=False,
                    )

                    if result["exec_success"]:
                        logger.info(
                            f"Test case #{testcase_id} has been executed successfully"
                        )

                        if result["target_crashed"] != testcase.is_crash:
                            logger.warning(
                                f"Test case #{testcase_id} crash status mismatch. Replay result:\n{result}"
                            )

                        if result["target_timeout"] != testcase.is_hang:
                            logger.warning(
                                f"Test case #{testcase_id} hang status mismatch. Replay result:\n{result}"
                            )

                        if (
                            result["target_crashed"]
                            or result["target_timeout"]
                            or testcase.is_crash_or_hang()
                        ):
                            crash_or_hang_tc_ids.append(testcase_id)
                            if result["target_crashed"] or testcase.is_crash:
                                crash_cnt += 1
                            if result["target_timeout"] or testcase.is_hang:
                                hang_cnt += 1
                    else:
                        logger.error(f"Test case #{testcase_id} failed to execute")

                    # Run coverage script after execution
                    if cov_script:
                        l_per, l_abs, b_per, b_abs, _ = run_coverage_script(cov_script)

                # Always save record for symbolic testcases
                data = [
                    (
                        round(testcase.time_taken, 3)
                        if testcase.time_taken is not None
                        else -1
                    ),
                    testcase_id,
                    "symbolic",
                    round(total_usage.cost, 6),
                    crash_cnt,
                    hang_cnt,
                    testcase.is_target_covered,
                ]

                if cov_script:
                    data.extend([l_per, l_abs, b_per, b_abs])

                # Update the last record time
                last_record_time = time_taken

                with open(output_file, "a") as f:
                    f.write(",".join(map(str, data)) + "\n")
                logger.info(
                    f"--- Test case #{testcase_id} (symbolic): replay finished ---"
                )

            else:  # seed_type == 'afl'
                afl_seed = seed_obj
                assert isinstance(afl_seed, AFLSeed)

                logger.info(f"--- AFL seed {afl_seed.seed_id}: replay started ---")

                l_per, l_abs, b_per, b_abs = 0, 0, 0, 0

                try:
                    # Directly run with AFL seeds (instead of run_target()) for speed
                    actual_exec_cmd = afl_seed.exec_cmd.replace(
                        "seed", os.path.abspath(afl_seed.file_path)
                    )

                    # Prepare execution environment with extracted environment variables
                    exec_env = os.environ.copy()
                    if afl_seed.env_vars:
                        logger.debug(
                            f"Applying environment variables for AFL seed {afl_seed.seed_id}: {afl_seed.env_vars}"
                        )
                        exec_env.update(afl_seed.env_vars)

                    result = subprocess.run(
                        actual_exec_cmd,
                        cwd=get_project_dir(),
                        shell=True,
                        check=True,
                        capture_output=True,
                        timeout=timeout,
                        env=exec_env,
                    )
                    if result.returncode == 0:
                        logger.info(
                            f"AFL seed {afl_seed.seed_id} has been executed successfully"
                        )
                    else:
                        crash_or_hang_tc_ids.append(afl_seed.seed_id)
                        crash_cnt += 1
                        logger.debug(
                            f"AFL seed {afl_seed.seed_id} returned non-zero return code: {result.returncode}"
                        )
                except subprocess.TimeoutExpired:
                    crash_or_hang_tc_ids.append(afl_seed.seed_id)
                    hang_cnt += 1
                except Exception as e:
                    logger.error(f"AFL seed {afl_seed.seed_id} failed to execute: {e}")

                # Only re-run coverage script and update record periodically
                if time_taken >= last_record_time + 1:
                    if cov_script:  # Run coverage script
                        l_per, l_abs, b_per, b_abs, _ = run_coverage_script(cov_script)

                    data = [
                        round(time_taken, 3),
                        afl_seed.seed_id,
                        "afl",
                        round(total_usage.cost, 6),
                        crash_cnt,
                        hang_cnt,
                        False,
                    ]

                    if cov_script:
                        data.extend([l_per, l_abs, b_per, b_abs])

                    # Update the last record time
                    last_record_time = time_taken
                    # Save to replay record
                    with open(output_file, "a") as f:
                        f.write(",".join(map(str, data)) + "\n")
                logger.info(f"--- AFL seed {afl_seed.seed_id}: replay finished ---")

    logger.info(
        f"All seeds have been replayed (total: {len(all_seeds)}, symbolic: {len(valid_testcases)}, AFL: {len(afl_seeds)})"
    )
    if crash_or_hang_tc_ids:
        logger.info(
            f"Crash or hang seed ids (total: {len(crash_or_hang_tc_ids)}): {crash_or_hang_tc_ids}"
        )


def setup_replay_parser(subparsers):
    """Setup the statistics subcommand parser"""
    replay_parser = subparsers.add_parser("replay", help="replay the test case")
    replay_parser.add_argument(
        "out_dir",
        help="output directory that contains the test cases for replay",
    )
    replay_parser.add_argument(
        "project_dir",
        help="project directory where the target program (with coverage/sanitizer instrumentation) is located",
    )
    replay_parser.add_argument(
        "output_file",
        help="path to save coverage data",
    )
    replay_parser.add_argument(
        "--cov_script",
        help="path to the coverage script that outputs coverage data in format: line_cov_percentage,line_cov_absolute,branch_cov_percentage,branch_cov_absolute",
        required=False,
    )
    replay_parser.add_argument(
        "--timeout",
        type=int,
        help="under-test-program execution timeout in seconds",
        required=False,
        default=3,
    )

    return replay_parser

import argparse
import atexit
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from enum import Enum
from typing import TYPE_CHECKING

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

from app.utils.afl_utils import load_afl_config, merge_env_vars, normalize_cmd_for_afl
from app.utils.stats import global_stats
from app.utils.utils import get_project_dir

if TYPE_CHECKING:
    from app.agents.testcase import TestCaseManager


MAX_FUZZ_TIMEOUT = 3000  # in seconds, i.e., 50 minutes
AFL_COV_SLEEP_INTERVAL = 4  # afl-cov checks AFL queue every N seconds
AFL_COV_EXIT_TIMEOUT = (
    AFL_COV_SLEEP_INTERVAL * 120
)  # max wait time for afl-cov to exit after AFL stops, now 8 minutes
LATEST_BITMAP_FILENAME = (
    "latest_fuzz_bitmap"  # Fixed filename for cumulative coverage bitmap
)


class AflRunnerMode(Enum):
    RUN = "run"
    RESUME = "resume"


MAX_SEEDS_PER_SESSION = 5  # Maximum number of seeds allowed per fuzzing session

_AFL_RUNNER_DESCRIPTION = f"""Use this tool to run AFL++ fuzzing on the target program.

**Cost-Effectiveness:**
- Cost: LOW (no LLM inference cost, uses only CPU cycles)
- Speed: FAST (can generate hundreds of input variations per second)
- Coverage: Great for broad exploration and discovering "low-hanging fruit"

**PREFER FUZZING when:**
- You want to quickly explore variations and corner cases around existing test cases
- Coverage is still growing with fuzzing and the growth rate is still substantial
- You need broad exploration without specific hard constraints
- After symbolic execution discovered new paths - use fuzzing to explore nearby variations
- When new execution contexts (e.g., different command line arguments, new environment variables) have been discovered by symbolic analysis

**FUZZING LIMITATION:**
- Within a session, fuzzing can ONLY mutate input file content
- To explore paths requiring different command-line arguments or environment variables: start a NEW session (action="run") with a seed that has the desired execution context
- For paths requiring filesystem state changes (e.g., missing files, permission errors): use symbolic execution instead

**Parameters:**
- action: Either "run" (start new session with seeds) or "resume" (continue last session)
- timeout: Duration in seconds for this fuzzing run (max {MAX_FUZZ_TIMEOUT} seconds). Must be a positive integer.
- src_seed_ids: List of seed IDs to start from (max {MAX_SEEDS_PER_SESSION} seeds). Each can be:
    * symbolic seed: INTEGER (0 to N-1)
    * fuzzer seed: STRING in format "fuzzer_id:seed_id"
  If seeds have different execution commands, the most common one is used. Invalid seeds are skipped.

**Examples:**
- Single symbolic seed: [42]
- Multiple seeds: [0, 1, "0:id:000123,src:000000,op:havoc"]
- Seeds from last symbolic execution: [5, 6, 7] (if they are newly generated and covered promising new lines)

**Seed Selection Ideas (optional references):**
- Use newly generated seeds from symbolic execution to explore variations around new paths
- Combine diverse seeds covering different code regions - AFL++ splice/crossover may combine them (e.g., seed A passes auth check, seed B has valid format → combined seed may reach deeper code)
- When coverage plateaus, try seeds closer to uncovered regions (`query_for_seed` can help)

**The tool will automatically:**
- Use the execution command and input seed to start AFL++ fuzzing
- Load previous coverage bitmap if available (for cumulative coverage across runs)
- Run the fuzzer for the specified duration
- Save the updated bitmap for future runs
- Return fuzzer statistics and updated coverage information

**Cumulative Coverage Feature:**
- Coverage accumulates across all fuzzing sessions
- You can change seeds between runs while maintaining coverage history
- Only newly discovered coverage is reported
"""

# Define the AFL runner tool
AflRunnerTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="run_afl_fuzzer",
        description=_AFL_RUNNER_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [AflRunnerMode.RUN.value, AflRunnerMode.RESUME.value],
                    "description": "Action to perform: 'run' starts a new fuzzing session, 'resume' continues the last fuzzing session.",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Fuzzer runtime in seconds. Must be positive. Maximum is 3000 seconds (50 minutes).",
                },
                "src_seed_ids": {
                    "type": "array",
                    "items": {},
                    "description": f"List of seed IDs to start fuzzing from (max {MAX_SEEDS_PER_SESSION}). Each can be: integer (symbolic seed 0 to N-1) or string (fuzzer seed 'fuzzer_id:seed_id'). Not used if action is 'resume'.",
                },
            },
            "required": ["action", "timeout"],
        },
    ),
)


class AflRunner:
    """Class for running AFL++ locally as a subprocess."""

    def __init__(self, config_path: str) -> None:
        """
        Initialize the AFL runner.

        Args:
            config_path: Path to AFL configuration JSON file
        """
        self.config_path = config_path
        self.config = self._load_config_and_validate(config_path)
        self.seed_dir: str = ""
        self.output_dir: str = ""
        self.fuzzer_out_dir: str = (
            ""  # Parent dir of output_dir, where latest_fuzz_bitmap is stored
        )
        self.timeout: int = 0
        self.mode: AflRunnerMode | None = None

        # Target program command (without env vars and stdin redirection, using @@ as placeholder for input file)
        # e.g., "bc/bc" or "./program @@"
        self.target_program_cmd: str = ""

        # Environment variables extracted from target program's execution command
        self.cmd_env_vars: dict[str, str] = {}

        # Complete AFL fuzzer command list
        # e.g., ["afl-fuzz", "-i", "seeds", "-o", "output", "--", "bc/bc"]
        self.afl_cmd: list = []

        self.afl_process: subprocess.Popen | None = None
        self.afl_cov_process: subprocess.Popen | None = None
        self.afl_log_file = None  # Log file handle for AFL++ process
        self.afl_log_file_path: str | None = None  # Path to AFL++ log file

        # Some statistics before fuzzing starts, used to generate observation for LLM
        self.prior_queue_size: int = 0
        self.prior_total_edges: int | None = None
        self.prior_edges_found: int | None = None
        self.prior_bitmap_cvg: str | None = None
        self.prior_saved_crashes: int = 0
        self.prior_saved_hangs: int = 0

    def _load_config_and_validate(self, config_path: str) -> dict:
        """Load AFL configuration from JSON file."""
        config = load_afl_config(config_path)

        logger.debug(f"AFL root: {config['afl_root']}")
        logger.info(f"Loaded AFL config from {config_path}")
        logger.debug(f"AFL fuzz command: {config['afl_fuzz_command']}")
        logger.debug(f"AFL cov command: {config['afl_cov_command']}")

        return config

    def _get_latest_bitmap_path(self) -> str:
        """Get the absolute path to the latest_fuzz_bitmap file."""
        if not self.fuzzer_out_dir:
            raise RuntimeError(
                "fuzzer_out_dir must be set before accessing bitmap path"
            )
        return os.path.abspath(
            os.path.join(self.fuzzer_out_dir, LATEST_BITMAP_FILENAME)
        )

    def get_bitmap_path_if_exists(self) -> str | None:
        """Get existing bitmap path for cumulative coverage, or None if not exists."""
        latest_bitmap_path = self._get_latest_bitmap_path()
        if os.path.exists(latest_bitmap_path):
            return latest_bitmap_path
        return None

    def save_bitmap(self) -> None:
        """Copy the current session's bitmap to the fixed path for future sessions."""
        new_bitmap_path = os.path.join(self.output_dir, "default", "fuzz_bitmap")
        if os.path.exists(new_bitmap_path):
            latest_bitmap_path = self._get_latest_bitmap_path()
            shutil.copy(new_bitmap_path, latest_bitmap_path)
            logger.info(
                f"Updated latest bitmap from {self.output_dir} to: {latest_bitmap_path}"
            )
        else:
            logger.warning(
                f"Expected bitmap file not found: {new_bitmap_path}"
            )  # normal when 0 new corpus items found

    def _merge_env_vars(self, base_env: dict[str, str]) -> dict[str, str]:
        """
        Merge environment variables from AFL config and target program command, detecting conflicts.

        Process:
        1. Check for conflicts between config_env and command_env
        2. If conflicts exist, raise ValueError (early exit). If no conflicts, merge config_env and command_env
        3. Apply merged env to base_env (merged env has higher priority)
        4. Warn if overriding existing base_env values

        Args:
            base_env: Base environment to start with (usually os.environ.copy())

        Returns:
            Merged environment dictionary

        Raises:
            ValueError: If there are conflicting environment variables between config and command
        """
        config_env_vars = self.config.get("afl_env_vars", {})
        return merge_env_vars(base_env, config_env_vars, self.cmd_env_vars)

    def set_target_program_cmd(self, raw_cmd: str):
        """
        Normalize the target program command for AFL.

        This method:
        1. Extracts environment variables from command and saves to self.cmd_env_vars
        2. Removes stdin redirection patterns (AFL will handle stdin)
        3. Replaces 'seed' with '@@' for file input

        Args:
            raw_cmd: Raw execution command from user (e.g., "BC_LINE_LENGTH=80 bc/bc < seed")

        Sets:
            self.target_program_cmd: Normalized command for AFL (e.g., "bc/bc")
            self.cmd_env_vars: Extracted environment variables
        """
        self.cmd_env_vars, self.target_program_cmd = normalize_cmd_for_afl(raw_cmd)

        if self.cmd_env_vars:
            logger.info(
                f"Extracted environment variables from command: {self.cmd_env_vars}"
            )

    def run_fuzz(
        self,
    ) -> subprocess.CompletedProcess:
        """
        Run AFL++ locally as a subprocess.

        Returns:
            subprocess.CompletedProcess object with returncode and other attributes
        """

        self.afl_cmd = self._build_afl_command()

        assert self.seed_dir is not None and self.seed_dir != ""
        assert self.target_program_cmd is not None and self.target_program_cmd != ""
        assert self.afl_cmd is not None and len(self.afl_cmd) > 0
        assert self.output_dir is not None and self.output_dir != ""

        # Prepare environment variables, including AFL config environment variables and target program command environment variables - catch conflicts and return error
        try:
            env = self._merge_env_vars(os.environ.copy())
        except ValueError as e:
            # Environment variable conflict detected - return error to caller
            conflict_details = str(e)
            error_msg = (
                "Environment variable conflict detected between AFL config and target program command:\n"
                f"{conflict_details}\n\n"
                "Since the AFL config file cannot be changed during runtime (it's fixed for the entire session), you may need to change other seed input files without the conflicting environment variables."
            )
            logger.error(error_msg)

            # Return a CompletedProcess with error code and stderr containing error message
            return subprocess.CompletedProcess(
                args=self.afl_cmd,
                returncode=1,  # Non-zero return code indicates error
                stdout=None,
                stderr=error_msg,
            )

        # Set working directory for AFL
        cwd = self.config.get("afl_root", None)
        assert cwd is not None

        logger.info(
            "Starting AFL++ with command: '{}', additional environment variables from target program: '{}'",
            shlex.join(self.afl_cmd),
            ",".join(f"{k}={v}" for k, v in self.cmd_env_vars.items()),
        )
        logger.info("Output directory: {}", self.output_dir)
        logger.info("Working directory: {}", cwd)

        # Start AFL process
        # Place log file in parent directory to avoid polluting AFL's output_dir
        # AFL++ expects output_dir to be empty or non-existent in RUN mode
        parent_dir = os.path.dirname(self.output_dir)
        output_dirname = os.path.basename(self.output_dir)
        log_file_path = os.path.join(parent_dir, f"{output_dirname}_afl.log")
        logger.info("AFL++ log file: {}", log_file_path)

        # In RUN mode, ensure output_dir is clean (AFL expects empty or non-existent dir)
        # In RESUME mode, output_dir should already exist from previous run
        if self.mode == AflRunnerMode.RUN:
            if os.path.exists(self.output_dir):
                # This is possible when last fuzzing session was not successful
                # Just remove the output directory and continue
                shutil.rmtree(self.output_dir)
        elif self.mode == AflRunnerMode.RESUME:
            # In RESUME mode, output_dir must already exist
            if not os.path.exists(self.output_dir):
                raise RuntimeError(
                    f"Cannot resume: output directory does not exist: {self.output_dir}"
                )

        # Ensure parent directory exists for log file
        os.makedirs(parent_dir, exist_ok=True)
        # Save log file path for later reference
        self.afl_log_file_path = log_file_path
        # Note: Don't use 'with' here as it would close the file before the process finishes
        # The file will be kept open and closed when the process terminates or when we call stop()
        self.afl_log_file = open(log_file_path, "a")
        self.afl_log_file.write(
            f"---- NEW FUZZING SESSION ----\n"
            f"Time: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Command: {shlex.join(self.afl_cmd)}\n"
            f"Additional environment variables from target program command: {self.cmd_env_vars}\n"
            f"Working directory: {cwd}\n"
            f"------LOGGING STARTED---------\n"
        )  # log, especially useful for resuming fuzzing sessions
        self.afl_log_file.flush()  # Ensure the header is written immediately
        self.afl_process = subprocess.Popen(
            self.afl_cmd,
            env=env,
            stdout=self.afl_log_file,
            stderr=subprocess.STDOUT,
            cwd=cwd,
            preexec_fn=os.setsid,  # isolate process group
        )

        if self.afl_process is None:
            raise RuntimeError(
                f"Failed to start AFL++ process with command: {shlex.join(self.afl_cmd)}"
            )

        assert self.afl_process.pid > 0

        logger.info("AFL++ process started with PID: {}", self.afl_process.pid)

        # Save cmd_env_vars to a file in the output directory
        self._save_cmd_env_vars()

        # Start afl-cov for "run" mode
        logger.info("Starting afl-cov in live mode")
        self._start_afl_cov_live()  # afl-cov will exit when  afl-fuzz has been stopped, so we should start it no matter what mode we are in (run and resume)

        # Wait for the specified timeout
        start_time = time.time()
        try:
            self.afl_process.wait(timeout=self.timeout + 30)
        except subprocess.TimeoutExpired:
            # Timeout reached, stop AFL gracefully
            logger.info("AFL++ exceeded timeout, stopping gracefully")
            self.stop()

        end_time = time.time()
        runtime = end_time - start_time

        logger.info("AFL++ fuzzing session completed. Runtime: {:.2f} seconds", runtime)

        # Create a CompletedProcess-like object
        returncode = self.afl_process.returncode
        stderr_msg = None

        # If AFL++ exited with non-zero code, read the last 30 lines of log for details
        # returncode == 0: success, no need to read log
        # returncode != 0: any failure (error or killed by signal), return log for caller to analyze
        if returncode is not None and returncode != 0:
            with open(self.afl_log_file_path) as f:
                lines = f.readlines()
                error_details = "".join(lines[-30:]) if lines else "No log content"
            stderr_msg = (
                f"AFL++ process exited with return code: {returncode}\n"
                f"Command: {shlex.join(self.afl_cmd)}\n"
                f"Additional environment variables from target program command: {self.cmd_env_vars}\n"
                f"Working directory: {cwd}\n"
                f"Last 30 lines of log:\n{error_details}"
            )
            logger.warning(stderr_msg)

            # AFL run failed, directly stop afl-cov
            self.stop_afl_cov()
        else:
            # Save bitmap for cumulative coverage across fuzzing sessions
            self.save_bitmap()

            # Wait for afl-cov to finish processing
            # afl-cov conduct periodic checks (every N seconds passed to --sleep option) to analyze the AFL queue and check if AFL has been stopped, so we need to wait for it to finish processing
            self._wait_for_afl_cov_exit()

        # Clean up the log file handle
        if hasattr(self, "afl_log_file") and self.afl_log_file:
            self.afl_log_file.close()
            self.afl_log_file = None

        result = subprocess.CompletedProcess(
            args=self.afl_cmd,
            returncode=returncode,
            stdout=None,
            stderr=stderr_msg,
        )

        return result

    def _build_afl_command(self) -> list[str]:
        """Build the AFL command line."""

        afl_fuzz_command = self.config["afl_fuzz_command"]

        cmd = [
            afl_fuzz_command,
            "-i",
            self.seed_dir,
            "-o",
            self.output_dir,
        ]

        # Add -B option for cumulative coverage if bitmap file exists
        if self.mode == AflRunnerMode.RUN:
            bitmap_path = self.get_bitmap_path_if_exists()
            if bitmap_path:
                cmd.extend(["-B", bitmap_path])
                logger.debug(f'Adding cumulative coverage bitmap: "-B {bitmap_path}"')

        # Add optional AFL flags from config
        if "afl_flags" in self.config:
            for flag, value in self.config["afl_flags"].items():
                if value is True:
                    cmd.append(flag)
                elif value is not False and value is not None:
                    cmd.extend([flag, str(value)])

        cmd.extend(["-V", str(self.timeout)])

        # Add the target command separator
        cmd.append("--")

        # Parse the target program command and add to AFL command
        exec_parts = shlex.split(self.target_program_cmd)
        cmd.extend(exec_parts)

        return cmd

    def _save_cmd_env_vars(self) -> None:
        """Save cmd_env_vars to a file in AFL output directory for reference."""
        if not self.cmd_env_vars:
            return

        try:
            # Wait a bit for AFL to create the output directory structure
            default_dir = os.path.join(self.output_dir, "default")
            for _ in range(20):
                if os.path.isdir(default_dir):
                    break
                time.sleep(1)

            if not os.path.isdir(default_dir):
                logger.warning("AFL default dir not found, skipping cmd_env_vars save")
                return

            env_file = os.path.join(default_dir, "target_program_env_vars")
            with open(env_file, "w") as f:
                f.write("# environment variables from target program command:\n")
                for key, value in self.cmd_env_vars.items():
                    f.write(f"{key}={value}\n")
            logger.debug(f"Saved cmd_env_vars to {env_file}")
        except Exception as e:
            logger.warning(f"Failed to save cmd_env_vars: {e}")

    def stop(self) -> None:
        """Stop the AFL fuzzer process gracefully."""
        if self.afl_process is None:
            logger.debug("No AFL process to stop")
            return

        poll_result = self.afl_process.poll()
        if poll_result is not None:
            logger.debug("AFL process already stopped")
            # Close log file if still open
            if hasattr(self, "afl_log_file") and self.afl_log_file:
                self.afl_log_file.close()
                self.afl_log_file = None
            return

        logger.info("Stopping AFL++ process (PID: {})", self.afl_process.pid)

        try:
            # Send SIGTERM to the process group
            os.killpg(os.getpgid(self.afl_process.pid), signal.SIGTERM)

            # Wait for process to terminate
            try:
                self.afl_process.wait(timeout=10)
                logger.info("AFL++ process stopped gracefully")
            except subprocess.TimeoutExpired:
                logger.warning("AFL++ process did not stop gracefully, forcing kill")
                os.killpg(os.getpgid(self.afl_process.pid), signal.SIGKILL)
                self.afl_process.wait()
        except Exception as e:
            logger.error("Error stopping AFL++ process: {}", e)
        finally:
            # Always close the log file after stopping the process
            if hasattr(self, "afl_log_file") and self.afl_log_file:
                self.afl_log_file.close()
                self.afl_log_file = None

    def _wait_for_afl_cov_exit(self) -> None:
        """Wait for afl-cov to exit, or stop it if timeout."""
        if self.afl_cov_process is None or self.afl_cov_process.poll() is not None:
            return

        logger.info("Waiting for afl-cov to exit...")
        try:
            self.afl_cov_process.wait(timeout=AFL_COV_EXIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            logger.warning("afl-cov timeout, stopping it")
            # Stop afl-cov first
            self.stop_afl_cov()
            # Then replay remaining seeds to collect coverage
            self._replay_remaining_seeds()
            return

        # Clean up (close log file handle, etc.)
        self.stop_afl_cov()

    def _parse_afl_cov_log_progress(self, log_path: str) -> int:
        """
        Parse afl-cov.log to find the last processed test case index (0-indexed).

        The log format: [+] AFL test case: id:000790,... (790 / 1050), cycle: 0
        Returns the index of last processed case (790), or -1 if none found.
        """
        last_processed = -1
        pattern = re.compile(r"\[\+\] AFL test case: id:(\d+),")

        try:
            with open(log_path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    match = pattern.search(line)
                    if match:
                        current = int(match.group(1))
                        last_processed = max(last_processed, current)
        except Exception as e:
            logger.warning(f"Failed to parse afl-cov.log: {e}")
            return -1

        return last_processed

    def _get_sorted_queue_seeds(self, queue_dir: str) -> list[str]:
        """
        Get all seed files from queue directory, sorted by their ID number.

        Returns:
            List of full paths to seed files, sorted by id number.
        """
        if not os.path.isdir(queue_dir):
            return []

        seeds = []
        for filename in os.listdir(queue_dir):
            # Skip non-seed files (e.g., .state directory)
            if not filename.startswith("id:"):
                continue
            # Skip dot files and directories
            filepath = os.path.join(queue_dir, filename)
            if os.path.isfile(filepath):
                seeds.append(filename)

        def extract_id(path: str) -> int:
            try:
                name = os.path.basename(path)
                id_part = name.split(",")[0]  # "id:000123"
                return int(id_part.split(":")[1])
            except (IndexError, ValueError):
                return 0

        seeds.sort(key=extract_id)
        return seeds

    def _replay_remaining_seeds(self) -> None:
        """Replay remaining seeds to update gcda files when afl-cov times out."""
        try:
            afl_cov_log_path = os.path.join(
                self.output_dir, "default", "cov", "afl-cov.log"
            )
            if not os.path.exists(afl_cov_log_path):
                logger.warning("afl-cov.log not found, skipping replay")
                return

            last_idx = self._parse_afl_cov_log_progress(afl_cov_log_path)
            queue_dir = os.path.join(self.output_dir, "default", "queue")
            all_seeds = self._get_sorted_queue_seeds(queue_dir)
            # last_idx is 0-indexed, so remaining starts from last_idx + 1
            remaining_seeds = all_seeds[last_idx + 1 :] if all_seeds else []

            if not remaining_seeds:
                logger.warning(
                    f"All {len(all_seeds)} seeds already processed by afl-cov, no need to replay, but this function was still called, this is wired."
                )
                return

            logger.info(
                f"Starting dry run for global gcov collection: {len(remaining_seeds)} remaining seeds "
                f"(index {last_idx + 1} to {len(all_seeds) - 1})"
            )

            dry_run_start_time = time.time()
            gcov_cwd = get_project_dir()
            env = self._merge_env_vars(os.environ.copy())
            dry_run_count = 0

            for seed_path in remaining_seeds:
                self._run_seed_for_gcov(seed_path, gcov_cwd, env)
                dry_run_count += 1
                if dry_run_count % 10 == 0:
                    logger.info(
                        f"Dry run progress: {dry_run_count}/{len(remaining_seeds)}"
                    )

            dry_run_duration = time.time() - dry_run_start_time

            logger.info(
                f"Dry run completed: {dry_run_count}/{len(remaining_seeds)} seeds, "
                f"duration: {dry_run_duration:.2f}s"
            )
            if dry_run_duration > 60 * 5:
                logger.warning(
                    f"Dry run duration is still too long: {dry_run_duration:.2f}s"
                )
        except Exception as e:
            logger.warning(f"Dry run failed: {e}")

    def _run_seed_for_gcov(self, seed_path: str, cwd: str, env: dict[str, str]) -> None:
        """Run a seed file through the target program to update gcda files."""
        if "@@" in self.target_program_cmd:
            cmd = self.target_program_cmd.replace("@@", shlex.quote(seed_path))
        else:
            cmd = f"{self.target_program_cmd} < {shlex.quote(seed_path)}"

        try:
            subprocess.run(
                cmd,
                shell=True,
                cwd=cwd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1,
            )
        except Exception:
            pass

    def stop_afl_cov(self) -> None:
        """Stop the afl-cov process gracefully."""
        if self.afl_cov_process is None:
            return

        if self.afl_cov_process.poll() is not None:
            logger.debug("afl-cov process already stopped")
            return

        logger.info("Stopping afl-cov process (PID: {})", self.afl_cov_process.pid)

        try:
            # Send SIGTERM to the process group
            os.killpg(os.getpgid(self.afl_cov_process.pid), signal.SIGTERM)

            # Wait for process to terminate
            try:
                self.afl_cov_process.wait(timeout=10)
                logger.info("afl-cov process stopped gracefully")
            except subprocess.TimeoutExpired:
                logger.warning("afl-cov process did not stop gracefully, forcing kill")
                os.killpg(os.getpgid(self.afl_cov_process.pid), signal.SIGKILL)
                self.afl_cov_process.wait()
        except Exception as e:
            logger.error("Error stopping afl-cov process: {}", e)

    def _start_afl_cov_live(self) -> None:
        """
        Start afl-cov in live mode to monitor AFL fuzzing in real-time.
        This runs as a background process that continuously checks the AFL queue.
        """
        # Stop any existing afl-cov process first
        if self.afl_cov_process is not None:
            logger.debug(
                "Stopping existing afl-cov process: {}", self.afl_cov_process.pid
            )
            self.stop_afl_cov()

        afl_dir = os.path.abspath(os.path.join(self.output_dir, "default"))

        # Prepare environment variables - will raise ValueError if conflicts detected
        env = self._merge_env_vars(os.environ.copy())

        gcov_cwd = get_project_dir()
        afl_cov_cmd = [
            self.config["afl_cov_command"],
            "-d",
            afl_dir,
            "--coverage-cmd",
            self.target_program_cmd,  # Use the same target program command
            "--code-dir",
            gcov_cwd,
            "--quiet",
            "--live",  # live mode - keeps running
            "--sleep",
            str(AFL_COV_SLEEP_INTERVAL),
            "--coverage-include-lines",  # report line coverage
            "--disable-lcov-web",  # no HTML report generation
            "--disable-lcov-exclude-pattern",  # for faster coverage collection since this would call `lcov` only once (instead of two times), we will exclude system paths in the following processing,
            "--disable-coverage-init",  # accumulate coverage
        ]

        # afl-cov uses readelf to check that the binary has gcov support.
        # Skip the check on macOS where binaries are not ELF.
        if not os.access("/usr/bin/readelf", os.X_OK):
            afl_cov_cmd.extend(
                [
                    "--disable-gcov-check",
                    "1",
                    "--readelf-path",
                    shutil.which("readelf") or "/usr/bin/true",
                ]
            )

        if not os.access("/usr/bin/lcov", os.X_OK):
            lcov = shutil.which("lcov")
            if lcov:
                afl_cov_cmd.extend(
                    [
                        "--lcov-path",
                        f"{shlex.quote(lcov)} --ignore-errors source,mismatch,gcov,inconsistent",
                    ]
                )

        # In RESUME mode, start from where we left off
        if self.mode == AflRunnerMode.RESUME and self.prior_queue_size > 0:
            # In RESUME mode, all previous seeds have been processed
            # (either by afl-cov or by dry run if afl-cov timed out)
            afl_cov_cmd.extend(["--afl-queue-id-start", str(self.prior_queue_size)])
            logger.info(
                f"RESUME mode: afl-cov will start from queue id {self.prior_queue_size}"
            )

        logger.debug("afl-cov command: {}", shlex.join(afl_cov_cmd))
        logger.debug("afl-cov working directory: {}", gcov_cwd)

        # Wait for AFL to create the output directory
        for _ in range(20):
            if os.path.isdir(self.output_dir):
                break
            time.sleep(1)
        if not os.path.isdir(self.output_dir):
            raise RuntimeError(
                f"Output directory does not exist when starting afl-cov: {self.output_dir}"
            )

        # Start afl-cov as a background process
        # Capture stdout/stderr temporarily for startup error checking
        import tempfile

        startup_log = tempfile.TemporaryFile(mode="w+")

        self.afl_cov_process = subprocess.Popen(
            afl_cov_cmd,
            env=env,
            cwd=gcov_cwd,
            stdout=startup_log,
            stderr=subprocess.STDOUT,
            preexec_fn=os.setsid,  # isolate process group
        )

        logger.info("afl-cov process started with PID: {}", self.afl_cov_process.pid)

        # afl-cov's log file is automatically written to "{output_dir}/default/cov/afl-cov.log"
        afl_cov_log = os.path.join(self.output_dir, "default", "cov", "afl-cov.log")
        logger.info("afl-cov logs: {}", afl_cov_log)

        # Wait briefly and check if the process failed immediately
        time.sleep(3)
        ret = self.afl_cov_process.poll()
        if ret is not None:
            # Process exited immediately - likely failed
            startup_log.seek(0)
            log_content = startup_log.read().strip()
            startup_log.close()

            err_msg = f"afl-cov process exited immediately with return code: {ret}.\n"
            if log_content:
                err_msg += f"Output:\n{log_content}\n"
            logger.error(err_msg)
            self.afl_cov_process = None
        else:
            # Process started successfully, close the temporary log
            startup_log.close()

    def parse_afl_stats_and_update_prior_stats(self) -> str:
        """
        Parse AFL++ fuzzer_stats file to extract coverage statistics.

        Returns:
            Formatted string containing statistics
        """

        try:
            # Try to parse fuzzer_stats file if available
            stats_file = os.path.join(self.output_dir, "default", "fuzzer_stats")
            if not os.path.exists(stats_file):
                raise RuntimeError(
                    "AFL++ fuzzer_stats file not found. The fuzzer may not have started properly.\n"
                )

            stats = {}
            with open(stats_file) as f:
                for line in f:
                    if ":" in line:
                        key, value = line.strip().split(":", 1)
                        stats[key.strip()] = value.strip()

            end_time = max(
                int(stats.get("last_update")),
                int(stats.get("start_time")),
            )
            last_find_time = int(stats.get("last_find"))
            plateau_time_str = (
                f"{end_time - last_find_time} seconds ago"
                if last_find_time > 0
                else "No new path found yet"
            )

            # Parse crashes and hangs
            current_crashes = int(stats.get("saved_crashes"))
            current_hangs = int(stats.get("saved_hangs"))

            # Calculate delta for this fuzzing session
            delta_crashes = current_crashes - self.prior_saved_crashes
            delta_hangs = current_hangs - self.prior_saved_hangs

            # Update global stats with delta
            if delta_crashes > 0:
                global_stats.add_crash(delta_crashes)
                logger.info(
                    f"AFL++ found {delta_crashes} new crash(es), total: {global_stats.crashes}"
                )
            if delta_hangs > 0:
                global_stats.add_hang(delta_hangs)
                logger.info(
                    f"AFL++ found {delta_hangs} new hang(s), total: {global_stats.hangs}"
                )

            # Generate formatted statistics string
            formatted = "### Fuzzing Summary (extracted from `fuzzer_stats` file):\n"
            formatted += f"  - Running time: {stats['run_time']} seconds\n"
            formatted += f"  - # of queue cycles completed (cycles_done): {stats['cycles_done']}\n"
            formatted += f"  - # of cycles without any new paths found (cycles_wo_finds): {stats['cycles_wo_finds']}\n"

            new_seed_cnt = max(0, int(stats["corpus_count"]) - self.prior_queue_size)
            if new_seed_cnt < 0:
                logger.warning(
                    f"Corpus count decreased from {self.prior_queue_size} to {stats['corpus_count']}, this may be due to some seeds are empty (failed to be loaded for fuzzing) and the fuzzing campaign also failed to find any new paths, making the corpus_count decrease."
                )
                new_seed_cnt = 0
            formatted += f"  - # of interesting seeds saved in queue (corpus_count): {stats['corpus_count']} (+{new_seed_cnt} new seeds/paths in this run)\n"
            formatted += (
                f"  - # of crashes found (saved_crashes): {stats['saved_crashes']}"
                + (
                    f" (+{delta_crashes} new crashes in this run)"
                    if self.mode == AflRunnerMode.RESUME and delta_crashes > 0
                    else ""
                )
                + "\n"
            )
            # formatted += (
            #     f"  - Accumulated number of hangs found (saved_hangs): {stats['saved_hangs']}\n"
            #     + f" (+{delta_hangs} new hangs in this run)\n"
            #     if self.mode == AflRunnerMode.RESUME and delta_hangs > 0
            #     else ""
            # )
            formatted += f"  - Percentage of edge coverage found in the AFL bitmap so far (bitmap_cvg): {stats['bitmap_cvg']} (edges: {stats['edges_found']}/{stats['total_edges']})"
            if self.mode == AflRunnerMode.RESUME and self.prior_bitmap_cvg is not None:
                # Normally, prior_bitmap_cvg should not be None in RESUME mode, but it may be None if the previous run was not successful
                formatted += f", previous bitmap coverage before this resume: {self.prior_bitmap_cvg} (edges: {self.prior_edges_found}/{self.prior_total_edges})\n"
                try:
                    prior_bitmap_cvg = float(self.prior_bitmap_cvg.split("%")[0])
                    current_bitmap_cvg = float(stats["bitmap_cvg"].split("%")[0])
                    if prior_bitmap_cvg > current_bitmap_cvg:
                        logger.error(
                            f"Previous bitmap coverage {prior_bitmap_cvg} is greater than current bitmap coverage {current_bitmap_cvg}. This is wired."
                        )
                except Exception:
                    logger.error(
                        f"Error parsing bitmap coverage values: {self.prior_bitmap_cvg} and/or {stats['bitmap_cvg']}"
                    )
            else:
                formatted += "\n"

            formatted += f"  - Last found new path (i.e., new interesting seed): {plateau_time_str}\n"

            logger.debug("Generated AFL++ fuzzing summary string")

            self.prior_queue_size = int(stats["corpus_count"])
            self.prior_total_edges = int(stats["total_edges"])
            self.prior_edges_found = int(stats["edges_found"])
            self.prior_bitmap_cvg = str(stats["bitmap_cvg"])
            self.prior_saved_crashes = current_crashes
            self.prior_saved_hangs = current_hangs

            return formatted

        except Exception as e:
            raise RuntimeError(f"Error parsing AFL stats file: {e}")

    def cleanup(self) -> None:
        """
        Stop the AFL fuzzer and afl-cov processes and clean up.
        Safe to call multiple times (idempotent).
        """
        try:
            self.stop()
        except Exception as e:
            logger.debug("Error stopping AFL process during cleanup: {}", e)

        try:
            self.stop_afl_cov()
        except Exception as e:
            logger.debug("Error stopping afl-cov process during cleanup: {}", e)

        self.afl_process = None
        self.afl_cov_process = None


# Singleton instance
_afl_runner_instance: AflRunner | None = None


def _get_most_common_exec_cmd(exec_cmds: list[str]) -> str:
    """Get the most common execution command from a list (majority vote)."""
    from collections import Counter

    counter = Counter(exec_cmds)
    most_common = counter.most_common(1)[0][0]
    return most_common


def process_afl_runner_tool(
    timeout: int | None,
    action: str,
    src_seed_ids: list[int | str] | None,
    testcase_manager: "TestCaseManager",
) -> tuple[bool, str]:
    """
    Process AFL runner request by starting AFL++ fuzzing.

    Args:
        timeout: Fuzzer runtime in seconds
        action: Either "run" (start new) or "resume" (continue existing)
        src_seed_ids: List of source seed IDs (int for test case, str for fuzzer seed "fuzzer_id:seed_id")
        testcase_manager: TestCaseManager instance for accessing seeds and managing fuzzer sessions

    Returns:
        - Success status: bool
        - Status message with results or error message: str

    Raises:
        RuntimeError: If AFL runner is not available or fuzzing execution fails
    """
    # Make sure AFL runner is available
    runner = get_afl_runner_instance()
    if runner is None:
        raise RuntimeError("AFL runner not available!")

    # Validate timeout
    if timeout is None or not isinstance(timeout, int) or timeout <= 0:
        error_obs = "Error: timeout must be a positive integer (seconds)."
        logger.trace(error_obs)
        return False, error_obs

    # Cap timeout
    timeout = min(timeout, MAX_FUZZ_TIMEOUT)

    # Parse action string to enum
    try:
        mode = AflRunnerMode(action)
    except ValueError:
        error_obs = f"Invalid action: {action}. Must be either '{AflRunnerMode.RUN.value}' or '{AflRunnerMode.RESUME.value}'."
        logger.trace(error_obs)
        return False, error_obs

    target_exec_cmd: str | None = None  # with env vars and 'seed' file placeholder
    seed_dir: str | None = None
    output_dir: str | None = None

    # validating all parameters and preparing fuzzing input/output directories
    if mode == AflRunnerMode.RUN:
        # Validate src_seed_ids
        if src_seed_ids is None or not isinstance(src_seed_ids, list):
            error_obs = (
                "Error: src_seed_ids must be a list of seed IDs for 'run' action."
            )
            logger.trace(error_obs)
            return False, error_obs

        if len(src_seed_ids) == 0:
            error_obs = "Error: src_seed_ids cannot be empty for 'run' action."
            logger.trace(error_obs)
            return False, error_obs

        # Collect valid seeds: (seed_file_path, exec_cmd, seed_id_str)
        valid_seeds: list[tuple[str, str, str]] = []
        skipped_seeds: list[str] = []

        for seed_id in src_seed_ids:
            seed_path: str | None = None
            exec_cmd: str | None = None
            seed_id_str: str = ""

            if isinstance(seed_id, int):
                # Handle symbolic seed ID
                test_case = testcase_manager.get_testcase(seed_id)
                if test_case is None:
                    skipped_seeds.append(f"#{seed_id} (not found)")
                    continue
                seed_path = test_case.seed_file_path
                exec_cmd = test_case.exec_cmd
                seed_id_str = f"#{seed_id}"

            elif isinstance(seed_id, str):
                # Handle fuzzer seed format "fuzzer_id:seed_id"
                parts = seed_id.split(":", 1)
                try:
                    fuzzer_id = int(parts[0])
                    fuzzer_seed_id = parts[1]
                except (ValueError, IndexError):
                    skipped_seeds.append(f"'{seed_id}' (invalid format)")
                    continue

                try:
                    fuzzer_manager = testcase_manager.get_fuzzer_seed_manager(fuzzer_id)
                    seed_path = fuzzer_manager.get_seed_file_path(fuzzer_seed_id)
                    if seed_path is None:
                        skipped_seeds.append(
                            f"'{seed_id}' (not found in fuzzer #{fuzzer_id})"
                        )
                        continue
                    exec_cmd = fuzzer_manager.get_exec_command()
                    seed_id_str = f"fuzzer{fuzzer_id}:{fuzzer_seed_id}"
                except Exception as e:
                    skipped_seeds.append(f"'{seed_id}' (error: {e})")
                    continue
            else:
                skipped_seeds.append(
                    f"'{seed_id}' (invalid type: {type(seed_id).__name__})"
                )
                continue

            # Verify seed file exists
            if seed_path and os.path.exists(seed_path) and os.path.isfile(seed_path):
                valid_seeds.append((seed_path, exec_cmd, seed_id_str))
            else:
                skipped_seeds.append(f"seed_id (file not found: {seed_path})")

        # Check if we have any valid seeds
        if len(valid_seeds) == 0:
            error_obs = (
                f"Error: No valid seeds found. All seeds were skipped: {skipped_seeds}"
            )
            logger.trace(error_obs)
            return False, error_obs

        # Log skipped seeds if any
        if skipped_seeds:
            logger.warning(f"Skipped invalid seeds: {skipped_seeds}")

        # Determine target_exec_cmd (majority vote if different)
        exec_cmds = [ec.strip() for _, ec, _ in valid_seeds]
        unique_cmds = set(exec_cmds)
        target_exec_cmd = _get_most_common_exec_cmd(exec_cmds)

        # Separate seeds by whether they match the target exec_cmd
        matching_seeds = [
            (sp, ec, sid) for sp, ec, sid in valid_seeds if ec == target_exec_cmd
        ]
        mismatched_seeds = [
            (sp, ec, sid) for sp, ec, sid in valid_seeds if ec != target_exec_cmd
        ]

        # Build the final seed list: prioritize matching seeds, then add mismatched if room available
        final_seeds = matching_seeds[:]
        included_mismatched = []
        if len(final_seeds) < MAX_SEEDS_PER_SESSION and mismatched_seeds:
            remaining_slots = MAX_SEEDS_PER_SESSION - len(final_seeds)
            included_mismatched = mismatched_seeds[:remaining_slots]
            final_seeds.extend(included_mismatched)

        # Track seeds that couldn't be included due to limit
        excluded_mismatched = mismatched_seeds[len(included_mismatched) :]

        # Also check if matching seeds were truncated
        truncated_matching = []
        if len(matching_seeds) > MAX_SEEDS_PER_SESSION:
            truncated_matching = matching_seeds[MAX_SEEDS_PER_SESSION:]
            final_seeds = matching_seeds[:MAX_SEEDS_PER_SESSION]
            included_mismatched = []  # No room for mismatched seeds
            excluded_mismatched = mismatched_seeds

        valid_seeds = final_seeds

        if len(unique_cmds) > 1:
            logger.trace(
                f"Seeds have different execution commands. Using most common: '{target_exec_cmd}'"
            )
            if included_mismatched:
                logger.trace(
                    f"Included {len(included_mismatched)} seeds with different exec_cmd (room available)"
                )
            if excluded_mismatched:
                logger.trace(
                    f"Excluded {len(excluded_mismatched)} seeds with different exec_cmd (limit reached)"
                )

        # Prepare seed directory
        temp_seed_dir = os.path.join(testcase_manager.out_dir, "afl_in_temp")

        # Remove existing temp seed directory
        if os.path.exists(temp_seed_dir):
            if os.path.isdir(temp_seed_dir):
                shutil.rmtree(temp_seed_dir)
            else:
                os.remove(temp_seed_dir)
        # Create new temp seed directory
        os.makedirs(temp_seed_dir)

        runner.prior_queue_size = len(valid_seeds)
        runner.prior_total_edges = None
        runner.prior_edges_found = None
        runner.prior_bitmap_cvg = None
        runner.prior_saved_crashes = 0
        runner.prior_saved_hangs = 0

        # Copy all valid seeds to temp seed directory
        for i, (seed_path, _, _) in enumerate(valid_seeds):
            # Use index prefix to ensure unique filenames
            dest_name = f"seed_{i}_{os.path.basename(seed_path)}"
            shutil.copy(seed_path, os.path.join(temp_seed_dir, dest_name))
        seed_dir = temp_seed_dir

        # Auto-generate output_dir
        fuzzer_out_dir = os.path.abspath(
            os.path.join(testcase_manager.out_dir, "afl_dir")
        )
        output_dir = os.path.join(
            fuzzer_out_dir, str(len(testcase_manager.fuzzer_seed_managers))
        )

        runner.fuzzer_out_dir = fuzzer_out_dir
        runner.output_dir = os.path.abspath(output_dir)
        runner.seed_dir = os.path.abspath(seed_dir)
        runner.set_target_program_cmd(target_exec_cmd)

        # Build seed info for logging and observation
        seed_ids_str = ", ".join(sid for _, _, sid in valid_seeds)

        # Build observation info with command explanation
        seed_info_lines = []
        seed_info_lines.append(
            f"**Seeds used:** {len(valid_seeds)} seed(s): [{seed_ids_str}]"
        )
        seed_info_lines.append(f"**Execution command:** `{target_exec_cmd}`")
        seed_info_lines.append(
            "  - Note: `seed` in the command is a placeholder for the input file path (similar to AFL's `@@`)"
        )
        # Explain if command was selected by voting
        if len(unique_cmds) > 1:
            seed_info_lines.append(
                f"  - This command was selected by majority vote from {len(unique_cmds)} different commands across the provided seeds."
            )

        # Add warnings for mismatched seeds that were included
        if included_mismatched:
            seed_info_lines.append("")
            seed_info_lines.append(
                "**Warning:** The following seeds have different execution commands but were included anyway, due to room available:"
            )
            for sp, ec, sid in included_mismatched:
                seed_info_lines.append(f"  - Seed `{sid}`: original command was `{ec}`")
            seed_info_lines.append(
                "  - These seeds will be fuzzed using the primary command above, but their effectiveness may be limited since the command has changed. If you believe a specific seed is promising, consider running the fuzzer separately with its original command."
            )

        # Add warnings for mismatched seeds that were excluded due to limit
        if excluded_mismatched:
            seed_info_lines.append("")
            seed_info_lines.append(
                "**Warning:** The following seeds have different execution commands and were NOT included (seed limit reached):"
            )
            for sp, ec, sid in excluded_mismatched:
                seed_info_lines.append(f"  - Seed `{sid}`: command was `{ec}`")
            seed_info_lines.append(
                "  - If you want to fuzz these seeds, please run the fuzzer again with these seeds separately."
            )

        # Add notes for other exclusions
        exclusion_notes = []
        if skipped_seeds:
            exclusion_notes.append(
                f"Skipped {len(skipped_seeds)} invalid seed(s): {skipped_seeds}"
            )
        if truncated_matching:
            truncated_ids = [sid for _, _, sid in truncated_matching]
            exclusion_notes.append(
                f"Truncated {len(truncated_matching)} seed(s) due to limit: [{', '.join(truncated_ids)}]"
            )

        if exclusion_notes:
            seed_info_lines.append("")
            seed_info_lines.append("**Note:** " + "; ".join(exclusion_notes))

        runner.run_seed_info = "\n".join(seed_info_lines)
        logger.info(
            f"AFL runner started with {len(valid_seeds)} seed(s): [{seed_ids_str}], exec_cmd='{target_exec_cmd}', timeout={timeout}"
        )
    else:  # RESUME mode
        runner.seed_dir = "-"
        logger.info(f"AFL runner resumed with timeout={timeout}")

    runner.timeout = timeout
    runner.mode = mode

    # Start the fuzzer
    result = runner.run_fuzz()

    # Check if AFL++ failed with an actual error (not killed by timeout signal)
    # Extract signal: returncode < 0 => -returncode, >= 128 => returncode - 128
    rc = result.returncode
    sig = -rc if rc and rc < 0 else (rc - 128 if rc and rc >= 128 else None)
    is_timeout_kill = sig in [signal.SIGTERM, signal.SIGKILL]

    if rc != 0 and not is_timeout_kill:
        # Check if stderr contains error message (e.g., from environment variable conflict)
        error_obs = (
            f"Error: AFL++ fuzzing encountered issues (exit code: {rc}).\n"
            + f"Error details:\n{result.stderr}\n"
            + f"AFL++ output directory: {runner.output_dir}.\n"
            + f"Check the AFL++ log file for more details: {runner.afl_log_file_path}"
        )
        logger.trace(error_obs)
        return False, error_obs

    # Fuzzing execution successful!
    observation = "## AFL++ Fuzzing Results\n\n"

    # Add seed info for RUN mode
    if mode == AflRunnerMode.RUN and hasattr(runner, "run_seed_info"):
        observation += f"{runner.run_seed_info}\n\n"

    # Add basic statistics
    observation += runner.parse_afl_stats_and_update_prior_stats()

    # Process coverage results from afl-cov
    afl_output_dir = runner.output_dir
    fuzzer_delta_cov_path = os.path.join(
        afl_output_dir, "default", "cov", "id-delta-cov"
    )

    if not os.path.exists(fuzzer_delta_cov_path):
        raise RuntimeError(f"Coverage file not found at: {fuzzer_delta_cov_path}")

    fuzzer_queue_path = os.path.join(afl_output_dir, "default", "queue")

    # Import here to avoid circular dependency
    from app.agents.coverage import Coverage
    from app.agents.fuzzer_seed import FuzzerSeedManager

    global_coverage = Coverage.get_instance()

    if mode == AflRunnerMode.RESUME:
        # Fetch the latest seed manager
        fuzzer_seed_manager = testcase_manager.fuzzer_seed_managers[-1]
        orig_seed_count = fuzzer_seed_manager.count()
    elif mode == AflRunnerMode.RUN:
        # Initialize fuzzer seed manager
        logger.debug("Initializing fuzzer seed manager")
        # exec_cmd is available from the RUN mode logic above
        assert target_exec_cmd is not None
        fuzzer_seed_manager = FuzzerSeedManager(
            fuzzer_queue_path,
            target_exec_cmd,
        )
        fuzzer_id = testcase_manager.add_fuzzer_seed_manager(fuzzer_seed_manager)
        logger.info(f"Created new fuzzer seed manager #{fuzzer_id}")
        orig_seed_count = 0

    # Update from delta coverage file
    assert fuzzer_seed_manager is not None
    fuzzer_seed_manager.add_from_file(fuzzer_delta_cov_path)

    # Update global coverage from fuzzer seeds
    new_cov_by_file = global_coverage.sync_with_fuzzer_seeds(fuzzer_seed_manager)
    total_new_cov = sum(len(lines) for lines in new_cov_by_file.values())

    # Generate coverage report after syncing
    index_path = global_coverage.generate_coverage_report()
    if total_new_cov > 0:
        if index_path:
            logger.info(f"Coverage report updated: {index_path}")
            for file_path, line_numbers in new_cov_by_file.items():
                logger.debug(f"- {file_path}: {len(line_numbers)} new lines")
        coverage_info = ""
        coverage_info += f"\n  - # of seeds with new line coverage in this fuzzing session{' (incremented from the last session)' if mode == AflRunnerMode.RESUME else ''}: {fuzzer_seed_manager.count() - orig_seed_count}"
        coverage_info += f"\n  - # of new lines covered: {total_new_cov}\n"
        coverage_info += global_coverage.get_coverage_summary(new_cov_by_file)
        observation += coverage_info
        observation += "\nYou may continue this fuzzing session with action `resume`, if the coverage growth is promising.\n"
    else:
        observation += "\nNo new lines covered from fuzzer seeds.\n"

    # Update successful_generation_flags for src symbolic seeds (RUN mode only)
    if mode == AflRunnerMode.RUN and src_seed_ids is not None:
        # Determine success: new coverage or new seeds with coverage
        fuzz_success = total_new_cov > 0
        for seed_id in src_seed_ids:
            if isinstance(seed_id, int):
                # Only update symbolic seeds (int IDs)
                tc = testcase_manager.get_testcase(seed_id)
                if tc is not None:
                    tc.successful_generation_flags.append(fuzz_success)
                    tc.save_to_disk()
                    logger.debug(
                        f"Updated historical info for seed #{seed_id}: {fuzz_success}"
                    )

    return True, observation


def get_afl_runner_instance() -> AflRunner | None:
    """
    Get the current AFL runner instance (if any).

    Returns:
        The current AflRunner instance, or None if no session is active
    """
    return _afl_runner_instance


def initialize_afl_runner(config_path: str) -> AflRunner:
    """
    Initialize or get the AFL runner instance.

    Args:
        config_path: Path to AFL configuration file

    Returns:
        AflRunner instance
    """
    global _afl_runner_instance

    # Create new instance if none exists
    if _afl_runner_instance is None:
        logger.info("Initializing new AFL runner instance")
        _afl_runner_instance = AflRunner(config_path=config_path)

        # Register cleanup function on exit and signals
        atexit.register(_cleanup_on_exit)
        signal.signal(signal.SIGINT, _signal_handler)
        signal.signal(signal.SIGTERM, _signal_handler)
    else:
        logger.debug("Using existing AFL runner instance")

    return _afl_runner_instance


def _cleanup_on_exit() -> None:
    """
    Cleanup function called automatically on program exit.
    This is registered with atexit to ensure AFL processes are stopped.
    """
    global _afl_runner_instance

    if _afl_runner_instance is not None:
        logger.info("Program exiting, cleaning up AFL processes...")
        try:
            _afl_runner_instance.cleanup()
        except Exception as e:
            logger.error("Error during exit cleanup: {}", e)


def _signal_handler(signum, frame) -> None:
    """
    Signal handler for graceful shutdown on SIGINT (Ctrl+C) and SIGTERM.
    """
    signal_name = signal.Signals(signum).name
    logger.info("Received signal {}, initiating graceful shutdown...", signal_name)

    # Call cleanup
    _cleanup_on_exit()

    # Exit with appropriate code using os._exit to bypass atexit handlers
    # This prevents _cleanup_on_exit from being called twice
    os._exit(128 + signum)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=("Run AFL++ locally using the configured instrumented binary. ")
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Path to AFL configuration JSON file",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        required=True,
        help="Fuzzer runtime in seconds",
    )
    parser.add_argument(
        "--seeds",
        required=True,
        help="Path to seed corpus directory",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Path to output directory for AFL results",
    )
    parser.add_argument(
        "--exec-cmd",
        required=True,
        help="Full execution command (expects 'seed' placeholder) for the target",
    )

    args = parser.parse_args()

    try:
        # Initialize AFL runner with config only
        initialize_afl_runner(config_path=args.config)
        runner = get_afl_runner_instance()

        runner.timeout = args.timeout
        runner.mode = AflRunnerMode.RUN
        runner.seed_dir = args.seeds
        runner.output_dir = args.output
        runner.set_target_program_cmd(args.exec_cmd)

        # Run fuzzing with seed_dir
        result = runner.run_fuzz()
        print(f"AFL++ fuzzing completed with return code: {result.returncode}")

        runner.timeout = 10
        runner.mode = AflRunnerMode.RESUME
        runner.seed_dir = "-"
        result = runner.run_fuzz()
        print(f"AFL++ resumed fuzzing completed with return code: {result.returncode}")
    except Exception as e:
        logger.error("{}", e)
        sys.exit(1)


# For direct execution only
if __name__ == "__main__":
    main()

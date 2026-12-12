"""
Concolic execution command for ACE.
"""

import atexit
import concurrent.futures
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from enum import Enum

from loguru import logger

from app.agents.agent_scheduling import TestCaseScheduler
from app.agents.agent_solver import review_solve, solve
from app.agents.agent_summarizer import review_summary, summarize
from app.agents.common import filter_instr_print, set_concolic_execution_state
from app.agents.coverage import Coverage
from app.agents.states import ConcolicExecutionState, TestcaseState
from app.agents.testcase import TestCase, TestCaseManager
from app.agents.trace import trace_compress
from app.data_structures import MessageThread
from app.model.common import Usage
from app.utils.gcov_stats import collect_gcov_stats
from app.utils.stats import global_stats
from app.utils.utils import (
    collect_trace_and_check_coverage,
    compress_repeating_sequences,
    format_code,
    get_tmp_project_dir,
    run_target,
    update_ce_start_time,
    update_output_dir,
    update_project_dir,
    update_sanitizer_dir,
    update_tmp_project_dir,
)


class GcovCoverageCollector:
    """Background thread that periodically collects gcov coverage stats."""

    def __init__(
        self,
        project_dir: str,
        out_dir: str,
        interval: int = 120,
        plateau_slot: int | None = None,
    ):
        """Initialize the coverage collector.

        Args:
            project_dir: Directory containing gcov data (.gcda files)
            out_dir: Output directory for coverage_summary.csv
            interval: Collection interval in seconds (default: 120 = 2 minutes)
            plateau_slot: Plateau time threshold in minutes. If branch coverage
                         doesn't increase for this duration, trigger graceful exit.
        """
        self.project_dir = project_dir
        self.out_dir = out_dir
        self.interval = interval
        self.csv_path = os.path.join(self.out_dir, "coverage_summary.csv")
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        # Plateau detection state
        self._plateau_slot = plateau_slot
        self._last_b_abs: int | None = None
        self._last_coverage_increase_time: float | None = None

    def start(self) -> None:
        """Start the background collection thread."""
        if self._thread is not None and self._thread.is_alive():
            logger.warning("Coverage collector is already running")
            return

        # Initialize CSV file with header
        self._init_csv()

        self._stop_event.clear()
        # daemon=True ensures program can exit; atexit handler calls stop() for graceful shutdown
        self._thread = threading.Thread(target=self._collect_loop, daemon=True)
        self._thread.start()
        logger.info(
            f"Started coverage collector (interval={self.interval}s, output={self.csv_path})"
        )

    def stop(self) -> None:
        """Stop the background collection thread."""
        if self._thread is None:
            return

        self._stop_event.set()
        self._thread.join(timeout=5)
        if self._thread.is_alive():
            logger.warning("Coverage collector thread did not stop gracefully")
        else:
            logger.info("Coverage collector stopped")
        self._thread = None

    def _init_csv(self) -> None:
        """Initialize CSV file with header if it doesn't exist."""
        if not os.path.exists(self.csv_path):
            with open(self.csv_path, "w") as f:
                f.write("timestamp,crashes,hangs,cost,l_per,l_abs,b_per,b_abs\n")

    def _collect_loop(self) -> None:
        """Main collection loop running in background thread."""
        while not self._stop_event.is_set():
            # Wait for interval first, then collect
            if self._stop_event.wait(timeout=self.interval):
                break  # Stop signal received

            try:
                self._collect_and_write()
            except Exception as e:
                logger.debug(f"Coverage collection error: {e}")

    def _collect_and_write(self) -> None:
        """Collect coverage stats and write to CSV."""
        stats = collect_gcov_stats(self.project_dir)
        if stats is None:
            return

        timestamp = int(time.time())
        crashes, hangs = global_stats.get()
        total_cost = global_stats.total_cost
        with open(self.csv_path, "a") as f:
            f.write(
                f"{timestamp},{crashes},{hangs},{total_cost:.6f},{stats.l_per:.2f},{stats.l_abs},{stats.b_per:.2f},{stats.b_abs}\n"
            )
            f.flush()  # Ensure data is written to OS buffer immediately

        # Plateau detection: track branch coverage changes
        if self._plateau_slot is not None:
            if self._last_b_abs is None:
                # First collection, initialize
                self._last_coverage_increase_time = time.time()
            elif stats.b_abs > self._last_b_abs:
                # Coverage increased, update time
                self._last_coverage_increase_time = time.time()

            self._last_b_abs = stats.b_abs

            # Check if plateau threshold exceeded
            if (
                self._last_coverage_increase_time is not None
                and time.time() - self._last_coverage_increase_time
                > self._plateau_slot * 60
            ):
                logger.info(
                    f"Plateau detected: branch coverage unchanged for {(time.time() - self._last_coverage_increase_time) / 60:.1f} minutes"
                )
                self._handle_plateau_exit()

    def collect_now(self) -> None:
        """Force an immediate coverage collection."""
        try:
            self._collect_and_write()
        except Exception as e:
            logger.debug(f"Coverage collection error: {e}")

    def _handle_plateau_exit(self) -> None:
        """Handle plateau detection: kill AFL, then signal main thread to exit gracefully."""
        import signal

        # 0. Write plateau log to main log file
        self._write_plateau_log()

        # 1. Kill AFL and afl-cov processes if running
        from app.agents.tools.afl_runner import get_afl_runner_instance

        runner = get_afl_runner_instance()
        if runner is not None:
            logger.info("Stopping AFL and afl-cov due to coverage plateau...")
            runner.cleanup()  # cleanup() stops both AFL and afl-cov

            # 2. Manually print log summary when AFL is used
            # (AFL runner's signal handler will call os._exit() which skips
            #  ACE.py's signal handler that normally prints the summary)
            from app.utils.log_summary import print_log_summary

            print_log_summary()

        # 3. Send SIGTERM to main process to trigger exit
        logger.info("Sending SIGTERM to trigger shutdown...")
        os.kill(os.getpid(), signal.SIGTERM)

    def _write_plateau_log(self) -> None:
        """Log plateau detection information to the main log file."""
        crashes, hangs = global_stats.get()
        total_cost = global_stats.total_cost
        time_since_last_increase = (
            time.time() - self._last_coverage_increase_time
        ) / 60

        logger.info("=" * 50)
        logger.info("PLATEAU DETECTED - STOPPING EXECUTION")
        logger.info("=" * 50)
        logger.info(f"Plateau threshold: {self._plateau_slot} minutes")
        logger.info(
            f"Last coverage increase: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self._last_coverage_increase_time))}"
        )
        logger.info(f"Time since last increase: {time_since_last_increase:.1f} minutes")
        logger.info(f"Final branch coverage (b_abs): {self._last_b_abs}")
        logger.info(f"Total crashes: {crashes}")
        logger.info(f"Total hangs: {hangs}")
        logger.info(f"Total cost: ${total_cost:.6f}")
        logger.info("=" * 50)


# Global instance for accessing coverage collector
_gcov_coverage_collector: GcovCoverageCollector | None = None


def get_gcov_coverage_collector() -> GcovCoverageCollector | None:
    """Get the global GcovCoverageCollector instance.

    Returns:
        The GcovCoverageCollector instance, or None if not initialized.
    """
    return _gcov_coverage_collector


def _format_python_code(exec_code: str) -> str:
    """Format execution code.

    Args:
        exec_code (str): Execution code
    """
    exec_code_dict = {
        line_no: code for line_no, code in enumerate(exec_code.split("\n"), start=1)
    }
    return format_code(exec_code_dict, "python", numbered=False, qouted=True)


def _get_file_lines(
    file_path: str | None, line_range: tuple[int, int] | tuple[None, None]
) -> str:
    """Get the content of the file lines.

    Args:
        file_path (str): File path
        line_range (tuple): Line range
    """
    if file_path is None or line_range == (None, None):
        return None

    coverage = Coverage.get_instance()
    _contents = []
    for real_line in range(line_range[0], line_range[1] + 1):
        _contents.append(
            coverage.get_file_coverage(file_path).get_real_line_content(real_line)
        )
    return "\n".join(_contents)


def _generate_concolic_observation(
    test_cases: list[TestCase], time_taken: float
) -> tuple[str, dict[str, list[int]] | None]:
    """Generate observation from concolic execution results.

    Args:
        test_cases: List of test cases generated in this iteration
        time_taken: Time taken for symbolic execution

    Returns:
        tuple[str, dict[str, list[int]] | None]:
            - Observation message containing each test case's: target branches, coverage, and cost
            - Dict mapping file paths to list of accumulated new line numbers covered (None if no test cases)
    """
    assert test_cases is not None

    if len(test_cases) == 0:
        return (
            f"Symbolic execution failed. No test case generated in {time_taken:.2f} seconds",
            None,
        )

    assert len(test_cases) > 0

    observation_parts = []
    observation_parts.append("## Symbolic Execution Results")
    observation_parts.append(
        f"Generated {len(test_cases)} new test case(s) in {time_taken:.2f} seconds"
    )
    observation_parts.append(
        '_List of numbers after each colon in "New coverage:" are newly covered line numbers and are compressed (e.g. [1,2,3]→[1-3], ranges may span non-executable lines)_'
    )

    total_cost = 0.0
    total_new_lines = 0
    all_covered_files: dict[str, list[int]] = {}

    for tc in test_cases:
        # Collect information for each test case
        tc_info = []
        tc_info.append(f"### Seed ID: {tc.id}")

        # 1. Target branch and whether it was reached
        tc_info.append(f"Target branch: {tc.target_branch}")

        file_path = tc.target_file_lines[0]
        line_range = tc.target_file_lines[1]
        tc_info.append(
            f"Expected to cover: {file_path}:{line_range[0]}-{line_range[1]}"
        )

        reached_status = "REACHED" if tc.is_target_covered else "NOT REACHED"
        tc_info.append(f"Status: {reached_status}")

        # 2. Newly covered lines by file
        tc_info.append(tc.get_coverage_information_str())

        # Accumulate for summary - merge line number lists
        if tc.newly_covered_lines_by_file:
            for file_path, line_numbers in tc.newly_covered_lines_by_file.items():
                if file_path not in all_covered_files:
                    all_covered_files[file_path] = []
                all_covered_files[file_path].extend(line_numbers)

        # 3. Execution command and seed generator (only for seeds with new coverage)
        if tc.newly_covered_lines > 0:
            if tc.exec_cmd:
                tc_info.append(f"Exec command: `{tc.exec_cmd}`")
            if tc.seed_file_code:
                tc_info.append("Seed generator:")
                tc_info.append("```python")
                tc_info.append(tc.seed_file_code.strip())
                tc_info.append("```")

        # 4. Cost
        tc_cost = tc.usage["TOTAL"].cost
        tc_info.append(f"Cost: ${tc_cost:.2f}")
        total_cost += tc_cost

        # 5. Add special markers for crashes/hangs (only if True)
        if tc.is_crash:
            tc_info.append(
                "Valuable hint: This test case CRASHED the target program (its coverage may be incomplete due to the crash)"
            )
        if tc.is_hang:
            tc_info.append(
                "Valuable hint: This test case HUNG the target program (its coverage may be incomplete due to the hang)"
            )

        observation_parts.append("\n".join(tc_info))
        observation_parts.append("")  # Empty line between test cases
        total_new_lines += tc.newly_covered_lines

    # Add summary (detailed coverage will be shown in _build_user_prompt)
    observation_parts.append("### Summary")
    observation_parts.append(
        f"Generated {len(test_cases)} new test case(s) at cost ${total_cost:.2f}\n"
        f"Total New Coverage: +{total_new_lines} lines"
    )

    observation_parts.append("")
    return "\n".join(observation_parts), all_covered_files


class TestCaseSelection(Enum):
    LLM = "llm"
    RANDOM = "random"
    DFS = "dfs"


def solve_and_execute(
    tc: TestCase,
    summarize_msg_thread: MessageThread,
    exec_timeout: int,
    disable_review: bool = True,
    external_instr: bool = False,
    external_cov_dir: str = None,
):
    # process single test case, including solve and execute
    try:
        tc.add_state(TestcaseState.SOLVE)
        tc.save_to_disk()
        solver_msg_thread = None

        while tc.current_state != TestcaseState.FINISHED:

            usage_details = {"TOTAL": Usage()}

            if disable_review:
                assert not str(tc.current_state).startswith("REVIEW")

            if (
                tc.current_state == TestcaseState.SOLVE
                or tc.current_state == TestcaseState.REVIEW_SUMMARY_SOLVE
            ):
                # Solve constraints to generate new inputs
                if tc.current_state == TestcaseState.SOLVE:
                    logger.info(
                        "TestCase #{}: Solving path constraint...",
                        tc.id,
                    )
                else:
                    logger.info(
                        "TestCase #{}: Solving constraints after reviewing summarizer...",
                        tc.id,
                    )

                (
                    tc.is_satisfiable,
                    tc.seed_file_code,
                    tc.exec_cmd,
                    usage_details,
                    msg_thread,
                ) = solve(
                    tc.src_exec_cmd,
                    _format_python_code(tc.src_seed_file_code),
                    tc.target_path_constraint,
                )

                solver_msg_thread = msg_thread.copy()

                if tc.is_satisfiable:
                    logger.info("Constraints were satisfiable.")
                    # Constraints were satisfiable, use the new execution
                    if tc.current_state == TestcaseState.SOLVE:
                        next_state = TestcaseState.EXECUTE
                    elif tc.current_state == TestcaseState.REVIEW_SUMMARY_SOLVE:
                        next_state = TestcaseState.REVIEW_SUMMARY_EXECUTE
                else:
                    # Constraints were unsatisfiable, finish the test case
                    next_state = TestcaseState.FINISHED

            elif tc.current_state == TestcaseState.REVIEW_SOLVER:
                # Review solver's solution
                logger.info("TestCase #{}: Reviewing solver's solution...", tc.id)

                (
                    need_adjust,
                    corrected_seed_gen_code,
                    corrected_exec_command,
                    usage_details,
                    msg_thread,
                ) = review_solve(solver_msg_thread)

                if need_adjust:
                    assert corrected_seed_gen_code is not None
                    assert corrected_exec_command is not None
                    # Solver solution was incorrect and has been corrected
                    logger.info(
                        "TestCase #{}: Solver solution was incorrect. Will try corrected solution.",
                        tc.id,
                    )
                    tc.seed_file_code = corrected_seed_gen_code
                    tc.exec_cmd = corrected_exec_command
                    next_state = TestcaseState.REVIEW_SOLVER_EXECUTE
                else:
                    # Solver was correct, problem must be in summarizer
                    logger.info(
                        "TestCase #{}: Solver solution was correct. Problem is in summarizer's constraints.",
                        tc.id,
                    )
                    next_state = TestcaseState.REVIEW_SUMMARY

            elif tc.current_state == TestcaseState.REVIEW_SUMMARY:
                logger.info(
                    "TestCase #{}: Reviewing previous path constraint...", tc.id
                )

                (
                    is_summarizer_correct,
                    corrected_path_constraint,
                    usage_details,
                    msg_thread,
                ) = review_summary(
                    summarize_msg_thread,
                    tc.exec_cmd,
                    _format_python_code(tc.seed_file_code),
                    tc.execution_summary,
                )

                if not is_summarizer_correct:
                    # Summarizer was incorrect, apply corrections
                    logger.info(
                        "TestCase #{}: Previous path constraint was incorrect. Will try with corrected information.",
                        tc.id,
                    )
                    tc.target_path_constraint = corrected_path_constraint

                    next_state = TestcaseState.REVIEW_SUMMARY_SOLVE
                else:
                    # Summarizer was correct, but something else is wrong
                    # This is a fallback case - ideally we should never get here
                    logger.warning(
                        "TestCase #{}: Both summarizer and solver were correct, but target is still not covered.",
                        tc.id,
                    )
                    next_state = TestcaseState.FINISHED

            elif (
                tc.current_state == TestcaseState.EXECUTE
                or tc.current_state == TestcaseState.REVIEW_SOLVER_EXECUTE
                or tc.current_state == TestcaseState.REVIEW_SUMMARY_EXECUTE
            ):
                # Execute the test case and collect trace
                result = run_target(
                    tc.exec_cmd, tc.seed_file_code, timeout=exec_timeout
                )

                if not result["exec_success"]:
                    raise Exception(
                        "TestCase #{}: The python execution should be successful, as guaranteed by previous state. However, the execution failed: {}",
                        tc.id,
                        (result["exec_error"]),
                    )

                tc.execution_trace = (
                    result["target_stderr"]
                    if not external_instr
                    else Coverage.collect_trace_from_gcov(external_cov_dir)
                )
                tc.returncode = result["target_return_code"]

                if result["target_timeout"]:
                    tc.is_hang = True
                    logger.warning(
                        "Test case #{} timed out, exec code:\n{}",
                        tc.id,
                        tc.exec_cmd,
                    )

                if result["target_crashed"]:
                    tc.is_crash = True
                    tc.crash_info = f"Crash reason: {result['target_crash_reason']}\nStderr:\n{filter_instr_print(result['target_stderr'])}"

                    logger.warning(
                        "Test case #{} crashed, crash info:\n{}",
                        tc.id,
                        tc.crash_info,
                    )
                    logger.debug(
                        "Code of crashed test case #{}:\n{}",
                        tc.id,
                        tc.exec_cmd,
                    )

                if result["seed_file_path"]:
                    tc.seed_file_path = result["seed_file_path"]

                # Process execution trace and check coverage
                assert tc.target_file_lines[0] is not None
                (
                    tc.newly_covered_lines,
                    tc.newly_covered_lines_by_file,
                    tc.is_target_covered,
                    tc.execution_summary,
                ) = collect_trace_and_check_coverage(
                    tc.execution_trace,
                    tc.target_file_lines,
                    external_instr=external_instr,
                )
                tc.new_coverage = True if tc.newly_covered_lines > 0 else False

                logger.info(
                    "TestCase #{}: Target lines ({}) covered: {}. Newly covered code lines: {}",
                    tc.id,
                    tc.target_file_lines,
                    tc.is_target_covered,
                    tc.newly_covered_lines,
                )

                # Determine next state
                if tc.is_valuable() or tc.is_crash_or_hang():
                    next_state = TestcaseState.FINISHED
                else:
                    logger.info(
                        "TestCase #{}: Target lines are not covered and code coverage is also not improved.",
                        tc.id,
                    )
                    if tc.current_state == TestcaseState.EXECUTE:
                        if disable_review:
                            next_state = TestcaseState.FINISHED
                        else:
                            logger.info(
                                "TestCase #{}: We need to first review the solver's solution.",
                                tc.id,
                            )
                            next_state = TestcaseState.REVIEW_SOLVER
                    elif tc.current_state == TestcaseState.REVIEW_SOLVER_EXECUTE:
                        logger.info(
                            "TestCase #{}: We need to then review the summarizer's constraints.",
                            tc.id,
                        )
                        next_state = TestcaseState.REVIEW_SUMMARY
                    elif tc.current_state == TestcaseState.REVIEW_SUMMARY_EXECUTE:
                        logger.info(
                            "TestCase #{}: All reviews are done, but still not covered.",
                            tc.id,
                        )
                        next_state = TestcaseState.FINISHED

            tc.add_usage(usage_details)
            tc.add_state(next_state)
            # Explicitly save the test case
            tc.save_to_disk()
    except Exception as e:
        logger.error(f"TestCase #{tc.id}: Exception during solve_and_execute: {e}")
        # Ensure the exception is propagated up
        raise


class TaskExecutor:
    """Class to manage concurrent task execution using a thread pool."""

    def __init__(self, max_workers=10):
        """Initialize the task executor with a thread pool.

        Args:
            max_workers (int): Maximum number of concurrent workers in the thread pool
        """
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
        self.submitted_futures = (
            {}
        )  # Map future to testcase id for better status reporting
        self.futures_lock = threading.Lock()

        # Register cleanup method to be called at program exit
        atexit.register(self.cleanup)

    def cleanup(self):
        """Clean up thread pool resources"""
        logger.debug("Shutting down thread pool executor...")
        self.executor.shutdown(wait=True)
        logger.debug("Thread pool executor has been shut down.")

    def submit_task(self, func: Callable, tc: TestCase, kwargs: dict):
        """Submit a test case to the thread pool for processing

        Args:
            tc (TestCase): The test case to process
            msg_thread (MessageThread): Message thread for the test case
            timeout (int): Execution timeout in seconds

        Returns:
            Future: The future representing the submitted task
        """
        logger.info(f"Submitting TestCase #{tc.id} to thread pool")

        future = self.executor.submit(func, tc, **kwargs)

        with self.futures_lock:
            self.submitted_futures[future] = tc.id

        logger.debug(f"TestCase #{tc.id} successfully submitted")
        return future

    def wait_for_all_tasks(self):
        """Wait for all submitted tasks to complete"""
        with self.futures_lock:
            if not self.submitted_futures:
                logger.info("No tasks to wait for")
                return

            # Create a copy of the mapping to work with
            futures_map = self.submitted_futures.copy()
            self.submitted_futures.clear()

        total_tasks = len(futures_map)
        completed_tasks = 0

        logger.info(
            f"Waiting for {total_tasks} test cases to complete: {list(futures_map.values())}"
        )

        # Process futures as they complete
        for future in concurrent.futures.as_completed(futures_map.keys()):
            tc_id = futures_map[future]
            completed_tasks += 1

            try:
                # Get the result, which will raise any exception that occurred
                future.result()
                logger.info(
                    f"TestCase #{tc_id} completed successfully ({completed_tasks}/{total_tasks})"
                )
            except Exception as e:
                logger.error(f"Exception in TestCase #{tc_id}: {e}")
                # Re-raise the exception
                raise


def run_concolic_execution(
    project_dir,
    out_dir,
    timeout,  # seconds
    test_selection: TestCaseSelection,
    initial_seed_generator=None,
    initial_execution=None,
    rounds=None,
    resume_in=None,
    plateau_slot=None,
    parallel_num=5,
    external_instr=False,
    cov_interval=2,  # minutes
    afl_config=None,
):
    """Run concolic execution phase using a state machine approach.

    Testcase states:
    - SUMMARIZE: Analyze execution paths and generate constraints
    - SOLVE: Solve constraints to generate new inputs
    - EXECUTE: Execute the NEW test case, collect traces, and check if target lines are covered
    - REVIEW_SOLVER: Review solver solution when target lines aren't covered
    - REVIEW_SOLVER_EXECUTE: Execute corrected solver solution
    - REVIEW_SUMMARY: Problem in summarizer, try a different branch
    - REVIEW_SUMMARY_SOLVE: Solve the new constraints after reviewing summarizer
    - REVIEW_SUMMARY_EXECUTE: Execute after reviewing summarizer and solve the new constraints
    - FINISHED: Finished
    """

    if not initial_execution and not resume_in:
        logger.error("Either exec_cmd or resume_in must be provided")
        sys.exit(1)

    if initial_seed_generator and resume_in:
        logger.error(
            "--resume_in and --exec_cmd are mutually exclusive. Only one should be provided."
        )
        sys.exit(1)

    if initial_execution and not initial_seed_generator:
        logger.error(
            "When using --execution_cmd, seed_generator_code must be provided. "
            "This should be generated from either --seed_generator or --seed_file."
        )
        sys.exit(1)

    out_dir = os.path.abspath(out_dir)
    update_output_dir(out_dir)

    # Initialize global coverage instance
    Coverage.get_instance(external_instr, project_dir, out_dir)
    instr_type = "external" if external_instr else "ConcoLLMic"
    logger.info(f"Using {instr_type} instrumentation...")

    logger.info(
        "Starting concolic execution phase, using testcase selection strategy: {}, parallel_num: {}, plateau_slot: {}, rounds: {}...",
        str(test_selection),
        parallel_num,
        f"{plateau_slot} minutes" if plateau_slot else "None",
        f"{rounds}" if rounds else "None",
    )

    update_project_dir(project_dir)
    update_output_dir(out_dir)

    # Use afl_root from afl_config as sanitizer directory (AFL is typically built with ASAN)
    if afl_config:
        import json

        with open(afl_config) as f:
            afl_cfg = json.load(f)
        if "afl_root" in afl_cfg:
            update_sanitizer_dir(afl_cfg["afl_root"])

    subprocess.run(f"find {project_dir} -name '*.gcda' -delete", shell=True)

    # prepare temporary project directory
    if external_instr:
        basename = os.path.basename(project_dir)
        tmp_project_dir = os.path.join("/tmp/ConcoLLMicProject", basename)
        os.makedirs(
            tmp_project_dir, exist_ok=True
        )  # create parent directory if not exists

        if os.path.exists(tmp_project_dir):
            if os.path.isdir(tmp_project_dir):
                shutil.rmtree(tmp_project_dir)
            else:
                os.remove(tmp_project_dir)

        # copy project directory to temporary project directory
        shutil.copytree(project_dir, tmp_project_dir)
        update_tmp_project_dir(tmp_project_dir)

    # Initialize TestCaseManager
    global_stats.reset()  # Reset global crash/hang counters

    testcase_manager: TestCaseManager = TestCaseManager(out_dir)

    # Initialize task executor for concurrent processing
    task_executor = TaskExecutor(max_workers=parallel_num)

    # Start background coverage collector (only for external instrumentation)
    global _gcov_coverage_collector
    overall_cov_collector: GcovCoverageCollector | None = None
    if external_instr:
        overall_cov_collector = GcovCoverageCollector(
            project_dir=project_dir,
            out_dir=out_dir,
            interval=cov_interval * 60,  # convert minutes to seconds
            plateau_slot=plateau_slot,  # plateau detection threshold in minutes
        )
        _gcov_coverage_collector = overall_cov_collector  # Set global reference
        overall_cov_collector.start()
        atexit.register(overall_cov_collector.stop)

    time_bias = 0

    if initial_execution and initial_seed_generator:
        result = run_target(initial_execution, initial_seed_generator, timeout=timeout)

        if not result["exec_success"]:
            logger.error("Initial test case execution failed: {}", result["exec_error"])
            sys.exit(1)

        if result["target_timeout"]:
            logger.error(
                "Initial test case execution timed out. Please increase the timeout limit (current timeout: {} seconds).".format(
                    timeout
                )
            )
            sys.exit(1)

        # Collect initial execution trace
        execution_trace = (
            result["target_stderr"]
            if not external_instr
            else Coverage.collect_trace_from_gcov(get_tmp_project_dir())
        )

        (
            new_covered_lines,
            new_covered_lines_by_file,
            is_target_lines_covered,
            execution_summary,
        ) = collect_trace_and_check_coverage(
            execution_trace,
            (None, (None, None)),
            add_coverage=True,
            external_instr=external_instr,
        )

        if new_covered_lines == 0:
            logger.error(
                "Initial test case execution did not cover any new lines, please check"
            )
            sys.exit(1)

        assert is_target_lines_covered

        # Create initial test case
        testcase_manager.add_initial_testcase(
            initial_execution,
            initial_seed_generator,
            execution_trace,
            execution_summary,
            new_covered_lines,
            new_covered_lines_by_file,
            seed_file_path=result.get("seed_file_path", None),
        )
    else:

        testcase_manager.load_testcases(resume_in)
        testcase_manager.save_all_testcases()  # "crashes_or_hangs" directory will also be synchronized

        # First, ensure the testcase is runable, using the first (initial) testcase as an example
        first_tc = testcase_manager.get_testcase(0)
        result = run_target(first_tc.exec_cmd, first_tc.seed_file_code, timeout=timeout)

        if not result["exec_success"]:
            logger.error("Initial test case execution failed: {}", result["exec_error"])
            sys.exit(1)

        if result["target_timeout"]:
            logger.error(
                "Initial test case execution timed out. Please increase the timeout limit (current timeout: {} seconds).".format(
                    timeout
                )
            )
            sys.exit(1)

        new_exe_trace = (
            result["target_stderr"]
            if not external_instr
            else Coverage.collect_trace_from_gcov(get_tmp_project_dir())
        )
        if new_exe_trace != testcase_manager.get_testcase(0).execution_trace:
            logger.error(
                "The execution trace of the initial testcase has changed. There may be some issues with the execution environment. New execution trace:\n{}",
                new_exe_trace,
            )
            sys.exit(1)

        # Then, using the execution trace of each testcase to replay the "coverage"
        for id, testcase in testcase_manager.test_cases.items():
            if testcase is None:
                logger.warning(
                    f"Test case #{id} not found, skipping coverage replay..."
                )
            elif testcase.execution_trace is not None:
                collect_trace_and_check_coverage(
                    testcase.execution_trace,
                    (None, (None, None)),
                    external_instr=external_instr,
                )

        time_bias = testcase_manager.get_max_time_taken()
        crash_cnt, hang_cnt = testcase_manager.get_crash_and_hang_count()
        global_stats.set(crash_cnt, hang_cnt)

        logger.info(
            "Have loaded {} test cases, with time bias {} seconds, original crashes: {}, hangs: {}.",
            testcase_manager.next_testcase_id,
            time_bias,
            crash_cnt,
            hang_cnt,
        )

    # Force initial coverage collection after initialization
    if overall_cov_collector is not None:
        overall_cov_collector.collect_now()

    update_ce_start_time(time.time() - time_bias)

    under_gen_tc_msg_thread: dict[int, MessageThread] = (
        {}
    )  # if one testcase is finished, it should be removed

    under_gen_tcs: list[TestCase] = []

    round_cnt = 1
    cur_ce_state = ConcolicExecutionState.SELECT

    if test_selection == TestCaseSelection.DFS:
        priority_queue = deque()
        priority_queue.append(0)
        last_added_max_id = 0
    elif test_selection == TestCaseSelection.LLM:
        scheduler = TestCaseScheduler(afl_config)

    while round_cnt <= (rounds or float("inf")):
        logger.info(
            "====== Iteration {}: Current state: {} ======",
            round_cnt,
            str(cur_ce_state),
        )
        set_concolic_execution_state(cur_ce_state)
        match cur_ce_state:
            case ConcolicExecutionState.SELECT:
                selection_usage_details = {"TOTAL": Usage()}
                # select a test case
                if test_selection == TestCaseSelection.LLM:
                    symbolic_start_time = None

                    selected_testcase_id, goal, selection_usage_details, _ = (
                        scheduler.schedule(testcase_manager)
                    )

                elif test_selection == TestCaseSelection.RANDOM:
                    valuable_tc_ids = [
                        tc_id
                        for tc_id, tc in testcase_manager.test_cases.items()
                        if tc is not None and tc.is_valuable()
                    ]
                    assert len(valuable_tc_ids) > 0
                    selected_testcase_id = random.choice(valuable_tc_ids)
                    goal = None  # No goal for RANDOM strategy
                    logger.info(
                        f"Selecting test case using RANDOM STRATEGY from list: {valuable_tc_ids}"
                    )

                elif test_selection == TestCaseSelection.DFS:
                    for tc_id in range(
                        last_added_max_id + 1, testcase_manager.next_testcase_id
                    ):
                        tc = testcase_manager.get_testcase(tc_id)
                        if tc is not None and tc.is_valuable():
                            priority_queue.append(tc_id)
                    last_added_max_id = testcase_manager.next_testcase_id - 1

                    logger.info(
                        f"Selecting test case using DFS from list: {priority_queue if len(priority_queue) > 0 else 'empty (will use the first testcase)'}"
                    )
                    if len(priority_queue) > 0:
                        selected_testcase_id = priority_queue.pop()
                    else:
                        # start again?
                        selected_testcase_id = 0
                    goal = None  # No goal for DFS strategy

                src_testcase = testcase_manager.get_testcase(selected_testcase_id)

                logger.info(
                    "Using test case #{} as the base test case for concolic execution with goal: {}",
                    src_testcase.id,
                    goal,
                )

                # Always refresh execution summary but DO NOT update the original execution summary of the testcase (used as backup)
                _, _, _, latest_src_exec_summary = collect_trace_and_check_coverage(
                    src_testcase.execution_trace,
                    (None, (None, None)),
                    add_coverage=False,
                    external_instr=external_instr,
                )
                # record symbolic execution start time
                symbolic_start_time = time.time()
                # state transition
                cur_ce_state = ConcolicExecutionState.SUMMARIZE
            case ConcolicExecutionState.SUMMARIZE:
                # summarize the test case
                branches_yielded_cnt = 0

                ### ConcoLLMic instrumentation
                if not external_instr:

                    func_call_chain_list = [
                        (file, func)
                        for file, func, _ in trace_compress(
                            src_testcase.execution_trace
                        )
                    ]

                    # compress the repeating sequences
                    compressed_func_call_chain_list = compress_repeating_sequences(
                        func_call_chain_list
                    )

                    formatted_func_call_chain_list = []

                    for item_count_pair in compressed_func_call_chain_list:
                        item, count = item_count_pair
                        if isinstance(item, tuple):
                            file_name, func_name = item
                            formatted_func_call_chain_list.append(
                                f"[{file_name}]({func_name}){f'*{count}' if count > 1 else ''}"
                            )
                        elif isinstance(item, list):
                            assert len(item) >= 2
                            assert count > 1
                            combined_file_func_list = []
                            for file_name, func_name in item:
                                combined_file_func_list.append(
                                    f"[{file_name}]({func_name})"
                                )
                            formatted_func_call_chain_list.append(
                                f"[{'=>'.join(combined_file_func_list)}]*{count}"
                            )
                        else:
                            raise Exception(
                                f"Unexpected item format in compressed_func_call_chain_list: {item}"
                            )
                    if len(formatted_func_call_chain_list) > 500:
                        formatted_func_call_chain_list = formatted_func_call_chain_list[
                            :500
                        ] + ["...(truncated)"]
                    function_call_chain = " => ".join(formatted_func_call_chain_list)
                ### External instrumentation
                else:
                    function_call_chain = None  # TODO

                # Get generator and process generated branches
                branches_generator = summarize(
                    src_testcase.exec_cmd,
                    _format_python_code(src_testcase.seed_file_code),
                    latest_src_exec_summary,
                    goal,
                    function_call_chain,
                    testcase_manager.get_already_selected_branch_but_not_reached(
                        src_testcase.id
                    ),
                    parallel_num,
                )

                # Process each generated branch with its usage and message thread
                for branch_data in branches_generator:
                    # Unpack the yielded data
                    (
                        target_branch,
                        justification,
                        target_file_lines,
                        target_path_constraint,
                        usage_details,
                        current_msg_thread,
                    ) = branch_data

                    logger.info(f"Processing new branch: {target_branch}...")

                    target_lines_content = _get_file_lines(
                        target_file_lines[0], target_file_lines[1]
                    )

                    if target_lines_content:
                        assert (
                            len(target_lines_content.split("\n"))
                            == target_file_lines[1][1] - target_file_lines[1][0] + 1
                        )

                    # Create a new test case for each branch
                    new_testcase: TestCase = testcase_manager.create_new_testcase(
                        src_testcase.id,
                        latest_src_exec_summary,
                        target_branch,
                        justification,
                        target_file_lines,
                        target_lines_content,
                        target_path_constraint,
                    )

                    if branches_yielded_cnt == 0:
                        new_testcase.add_usage(
                            usage=selection_usage_details,
                            state=TestcaseState.SELECT,
                        )  # assign selection usage to the FIRST testcase
                    branches_yielded_cnt += 1
                    if branches_yielded_cnt > parallel_num:
                        logger.error(
                            f"Reached the maximum number ({parallel_num}) of branches to explore, but there are still branches to be processed...",
                        )
                    # Add current usage information
                    new_testcase.add_usage(
                        usage_details
                    )  # newly-generated testcase is in SUMMARIZE state
                    # Explicitly save the test case
                    new_testcase.save_to_disk()

                    # Store the message thread for this test case
                    under_gen_tc_msg_thread[new_testcase.id] = current_msg_thread.copy()
                    under_gen_tcs.append(new_testcase)

                    # use concurrent processing, submit tasks to the thread pool
                    task_executor.submit_task(
                        solve_and_execute,
                        under_gen_tcs[-1],
                        {
                            "summarize_msg_thread": under_gen_tc_msg_thread[
                                under_gen_tcs[-1].id
                            ],
                            "exec_timeout": timeout,
                            "disable_review": True,
                            "external_instr": external_instr,
                            "external_cov_dir": get_tmp_project_dir(),
                        },
                    )

                    logger.info(
                        f"Submitted new test case #{new_testcase.id} for solving and executing"
                    )

                # If no branches were generated, the should be prompt exceeded the token limit
                if branches_yielded_cnt == 0:
                    logger.error(
                        "No branches were selected and summarized during summarize process, maybe the prompt is too long"
                    )
                    cur_ce_state = ConcolicExecutionState.ITERATION_FINISHED
                else:
                    # state transition
                    cur_ce_state = ConcolicExecutionState.SOLVE_AND_EXECUTE
            case ConcolicExecutionState.SOLVE_AND_EXECUTE:
                # wait for all submitted test cases to finish
                logger.info(
                    f"Waiting for all submitted test cases to finish... (Round #{round_cnt})"
                )
                task_executor.wait_for_all_tasks()
                logger.info(
                    f"All test cases in round #{round_cnt} completed successfully"
                )

                # state transition
                cur_ce_state = ConcolicExecutionState.ITERATION_FINISHED
            case ConcolicExecutionState.ITERATION_FINISHED:
                # this iteration is finished, do some clean up and go to next iteration

                # update the successful generation flags of the src testcase
                success: bool = (
                    True if any(tc.is_valuable() for tc in under_gen_tcs) else False
                )
                src_testcase.successful_generation_flags.append(success)

                src_testcase.save_to_disk()

                symbolic_time_taken = time.time() - symbolic_start_time

                new_crashes = sum(1 for tc in under_gen_tcs if tc.is_crash)
                new_hangs = sum(1 for tc in under_gen_tcs if tc.is_hang)
                global_stats.add_crash(new_crashes)
                global_stats.add_hang(new_hangs)

                # Generate observation only for LLM scheduler (others don't use it)
                if test_selection == TestCaseSelection.LLM:
                    observation, changed_files = _generate_concolic_observation(
                        under_gen_tcs,
                        symbolic_time_taken,
                    )
                    # Update scheduler state for next iteration
                    scheduler.update_iteration_state(observation, changed_files)
                    logger.info(
                        f"Generated concolic execution observation:\n{observation}"
                    )

                under_gen_tc_msg_thread.clear()
                under_gen_tcs.clear()

                logger.info(
                    f"{testcase_manager.get_statistics()[1]}\nCrash count: {global_stats.crashes}, hang count: {global_stats.hangs}"
                )

                # state transition
                cur_ce_state = ConcolicExecutionState.SELECT
                round_cnt += 1


def setup_run_parser(parser):
    """Setup the run command parser."""
    run_parser = parser.add_parser(
        "run", help="run the concolic execution on an existing instrumented project"
    )
    run_parser.add_argument(
        "--project_dir",
        type=str,
        help="(instrumented) project directory",
        required=True,
    )
    run_parser.add_argument(
        "--exec_cmd",
        type=str,
        help="execution command to run the program (e.g., './program seed'). Required when not using --resume_in.",
        required=False,
        default=None,
    )
    run_parser.add_argument(
        "--seed_generator",
        type=str,
        help="path to seed generator file (Python code that generates the seed file). Required when using --exec_cmd and not using --seed_file.",
        required=False,
        default=None,
    )
    run_parser.add_argument(
        "--seed_file",
        type=str,
        help="path to seed file. A seed generator will be automatically generated from this file. Required when using --exec_cmd and not using --seed_generator.",
        required=False,
        default=None,
    )
    run_parser.add_argument(
        "--out",
        type=str,
        help="output directory",
        required=True,
    )
    run_parser.add_argument(
        "--resume_in",
        type=str,
        help="the original output directory to resume from",
        required=False,
        default=None,
    )
    run_parser.add_argument(
        "--rounds",
        type=int,
        help="number of rounds",
        required=False,
        default=None,
    )
    run_parser.add_argument(
        "--selection",
        type=str,
        help="test case selection method",
        required=False,
        default=TestCaseSelection.RANDOM,
        choices=[e.value for e in TestCaseSelection],
    )
    run_parser.add_argument(
        "--timeout",
        type=int,
        help="program execution timeout in seconds",
        required=False,
        default=3,
    )
    run_parser.add_argument(
        "--plateau_slot",
        type=int,
        help="plateau slot in minutes. The concolic execution will stop if the code coverage does not improve for this period of time (only used when --rounds is not specified, otherwise, the concolic execution will stop after running --rounds test cases).",
        required=False,
        default=None,
    )
    run_parser.add_argument(
        "--parallel_num",
        type=int,
        help="number of parallel testcase generation",
        required=False,
        default=5,
    )
    run_parser.add_argument(
        "--ext_cov",
        action="store_true",
        help="use external instrumentation (e.g. gcov)",
        required=False,
        default=False,
    )
    run_parser.add_argument(
        "--cov_interval",
        type=int,
        help="coverage collection interval in minutes (default: 2)",
        required=False,
        default=2,
    )
    run_parser.add_argument(
        "--afl_config",
        type=str,
        help="path to AFL++ config file",
        required=False,
        default=None,
    )
    return run_parser

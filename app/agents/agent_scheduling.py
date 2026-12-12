"""
This agent schedules test cases and testing strategies for further exploration.
"""

import time
from xml.sax.saxutils import unescape

from loguru import logger

from app.agents.common import MAX_TOOL_CALL_ATTEMPTS, Instructions, parse_tool_arguments
from app.agents.coverage import Coverage
from app.agents.testcase import TestCaseManager
from app.agents.tools import (
    AflRunnerTool,
    CoverageReportReaderTool,
    RoundSummaryTool,
    SeedQueryTool,
    SymbolicExecTool,
    ThinkingTool,
    process_afl_runner_tool,
    process_coverage_report_read,
    process_round_summary,
    process_seed_query,
    process_symbolic_exec_seed,
    process_thinking_tool,
)
from app.agents.tools.afl_runner import get_afl_runner_instance, initialize_afl_runner
from app.data_structures import MessageThread
from app.model import common
from app.model.common import (
    Usage,
    get_usage_input_part,
    get_usage_output_part,
    init_agent_usage_details,
    update_usage_details,
)

SYSTEM_PROMPT = f"""
You are an expert in test generation, coordinating expensive symbolic reasoning and fast fuzzing to systematically maximize code coverage. Your role is to make strategic decisions that balance coverage gain, cost efficiency, and time investment.

You will receive the overall status and coverage information of the testing process so far.

**Your Task:**
Analyze the current state and select the next action that maximizes ROI (Return on Investment) - achieving the best coverage gain relative to cost and time.

**Available Actions:**

1. **`{SymbolicExecTool["function"]["name"]}`** - Select a seed for symbolic execution
   - Cost: HIGH (expensive LLM inference and constraint solving)
   - Time: SLOW (minutes per exploration)
   - Best for: Hard-to-reach branches requiring complex constraints (e.g., checksums, specific byte sequences, environment variables)
   - When to use: Target specific under-covered promising code regions that fuzzing cannot easily explore

2. **`{AflRunnerTool["function"]["name"]}`** - Run fuzzing from strategically selected seeds
   - Cost: LOW (no LLM cost, uses CPU cycles)
   - Time: FAST (can generate many input variations per second)
   - How it works: You choose which seed(s) to start from - fuzzing will mutate them to explore nearby paths
   - Best for: Expanding coverage around seeds that are already close to interesting target code regions

3. **`{SeedQueryTool["function"]["name"]}`** - Query seeds covering specific code locations
   - Cost: NEGLIGIBLE (but with limited uses per round - {MAX_TOOL_CALL_ATTEMPTS} attempts, resets after `{RoundSummaryTool["function"]["name"]}`)
   - Best for: Locating seeds that are close to code regions of interest (can be used as starting points for both symbolic execution and fuzzing)

4. **`{CoverageReportReaderTool["function"]["name"]}`** - Read detailed coverage reports
   - Cost: NEGLIGIBLE (but with limited uses per round - {MAX_TOOL_CALL_ATTEMPTS} attempts, resets after `{RoundSummaryTool["function"]["name"]}`)
   - Best for: Detailed analysis of coverage in code files or modules to find promising code regions to explore before making expensive decisions

5. **`{ThinkingTool["function"]["name"]}`** - Reason about the best approach
   - Cost: MINIMAL (but with limited uses per round - {MAX_TOOL_CALL_ATTEMPTS} attempts, resets after `{RoundSummaryTool["function"]["name"]}`)
   - Best for: Complex decisions requiring careful consideration, analyzing trade-offs and planning strategies

6. **`{RoundSummaryTool["function"]["name"]}`** - Summarize the current exploration round
   - Cost: MINIMAL
   - When to use: AFTER each successful AFL or Symbolic Execution run (and after reviewing results)
   - Purpose: Record what you tried, what happened, and insights for future rounds
   - **Calling this tool resets all tool usage limits for the next round**

**Suggested Workflow per Round (flexible, for reference):**
1. Review current state and previous round summaries (if any)
2. Use query/report tools to gather information about promising targets
3. Decide on a target and select the appropriate method (AFL or Symbolic)
4. Execute ONE action (`run_afl_fuzzer` or `symbolic_execution`)
5. After the action completes, optionally use query/report tools to review detailed results
6. Call `{RoundSummaryTool["function"]["name"]}` to record your summary for this round
7. Go to next round...

You may adapt this flow based on the situation.

**Note:** If AFL/Symbolic execution fails with an error (e.g., invalid seed, wrong parameters), this does NOT count as a completed round. Fix the inputs and retry until successful execution.

**Key Mindset - Purposeful Exploration:**
Every action you take should be intentional with a clear target in mind:
- Before symbolic execution: identify WHICH code region to explore and WHY
- Before fuzzing: identify WHICH seeds to start from and WHY
- Use query/report tools to gather information that informs these strategic choices
- Learn from history: consider previous exploration results (what worked, what failed, what's been tried) when making decisions
Don't just "run fuzzing" or "do symbolic execution" - always have a specific exploration goal informed by past attempts.

**Strategic Guidelines:**

1. **Cost-Effectiveness**: Match the method to the problem
   - Fuzzing: fast and cheap, good for broad exploration and simple variations
   - Symbolic execution: expensive but precise, good for specific hard constraints
   - Choose based on the target's characteristics, not a fixed order

2. **Adaptive Strategy**: Respond to feedback, not fixed patterns
   - If one method shows diminishing returns, consider switching - but don't force alternation
   - Multiple consecutive fuzzing or symbolic runs are fine if they're making progress
   - Base decisions on current coverage trends and target characteristics

3. **ROI-Driven Targeting**: Maximize coverage per dollar/minute spent
   - Prioritize code regions with: (a) large uncovered blocks, (b) important functionality, (c) potential bugs
   - Avoid spending resources on tiny incremental gains (e.g., 1-2 lines)
   - Consider: "Is this target worth the cost of symbolic execution or long-term fuzzing?"

4. **Reachability Awareness**: Some code may be unreachable
   - Not all uncovered code is reachable via external inputs (command-line args, input files, environment variables)
   - If symbolic execution repeatedly fails to reach a target, it may be fundamentally unreachable - consider switching targets
   - Dead code, platform-specific code, or code requiring internal modifications should be deprioritized

5. **Module-Level Thinking**: Focus on under-explored modules
   - Target files/modules with low overall coverage rather than specific lines
   - Balance exploration across different parts of the codebase at a high level

6. **Execution Command Diversity**: Consider different execution contexts
   - Some paths are only reachable through specific command-line arguments or environment variables
   - Ensure diverse execution contexts are explored across different seeds

7. **Seed Naming**: 
   - Use INTEGER seed_id FOR symbolically generated test cases (format: 0 to N-1)
   - Use STRING in format "fuzzer_id:seed_id" FOR fuzzer seeds and use the *exact* name (provided by `{SeedQueryTool["function"]["name"]}` or other sources)

**Goal:** Maximize overall code coverage efficiently by making cost- and time-aware strategic decisions.


**CRITICAL Tool Calling Constraint:**
- You MUST call **only ONE** `{SymbolicExecTool["function"]["name"]}` OR `{AflRunnerTool["function"]["name"]}` per response
- You MAY call multiple instances of other tools (`{SeedQueryTool["function"]["name"]}`, `{CoverageReportReaderTool["function"]["name"]}`, `{ThinkingTool["function"]["name"]}`) in the same response
- Calling multiple AFL or Symbolic tools in a single response will cause system errors and fail the entire process
- Plan your exploration carefully: gather information with query/report tools, then commit to ONE action (AFL or Symbolic)
"""

SCHEDULING_TEMPERATURE = 0.0


class TestCaseScheduler:
    """Test case scheduler for concolic execution"""

    def __init__(self, afl_config: str | None = None):
        """Initialize the scheduler with a persistent message thread"""
        self.msg_thread = MessageThread(
            cache_ttl="1h"
        )  # Use 1-hour cache for scheduling agent
        self.afl_config = afl_config
        # Track state from last iteration
        self.last_changed_files: dict[str, list[int]] | None = (
            None  # file path -> list of new line_no covered
        )
        self.previous_observation: str | None = None
        self.last_symbolic_exec_tool_call_id: str | None = (
            None  # For delayed tool response
        )
        # Track current round number for display
        self.current_round: int = 0

        system_prompt = self._build_system_prompt()
        self.msg_thread.add_system(system_prompt)
        if self.afl_config is None or self.afl_config == "":
            logger.warning("AFL config file is not provided")
        else:
            logger.debug("AFL runner with config file: {}", self.afl_config)
            initialize_afl_runner(config_path=self.afl_config)
            logger.info("AFL runner initialized successfully")

    def update_iteration_state(
        self,
        observation: str | None,
        changed_files: dict[str, list[int]] | None,
    ) -> None:
        """Update state from last iteration for next scheduling.

        Args:
            observation: Observation from last symbolic execution
            changed_files: Dict mapping file paths to list of new line numbers covered
        """
        self.previous_observation = observation
        self.last_changed_files = changed_files

    def _build_system_prompt(self) -> str:
        """Build the system prompt for the scheduler"""
        return unescape(Instructions(instructions=SYSTEM_PROMPT).to_xml().decode())

    def _get_current_testing_state(self, tc_manager: TestCaseManager) -> str:
        # Add current state

        from app.commands.run import get_gcov_coverage_collector

        tc_symbolic = tc_manager.count()
        tc_fuzzer = tc_manager.get_fuzzer_seed_count()
        seed_info_lines = [
            "---",
            "# Current Testing State",
            f"- # of symbolic seeds: {tc_symbolic} (seed ID format: 0 to {tc_symbolic-1})",
            f"- # of fuzzer seeds: {tc_fuzzer} (seed ID format: 'fuzzer_id:seed_id')",
        ]

        # Add last branch coverage increase time if available
        cov_collector = get_gcov_coverage_collector()
        if cov_collector and cov_collector._last_coverage_increase_time:
            mins_ago = (time.time() - cov_collector._last_coverage_increase_time) / 60
            if (
                cov_collector._plateau_slot is not None
                and mins_ago > cov_collector._plateau_slot / 3
            ):
                remaining_mins = cov_collector._plateau_slot - mins_ago
                seed_info_lines.extend(
                    [
                        f"- **WARNING**: Last *code branch* coverage increase was {mins_ago:.1f} minutes ago!",
                        f"  - **CRITICAL**: Program will TERMINATE if no new branch coverage in {remaining_mins:.1f} more minutes (plateau threshold: {cov_collector._plateau_slot} min)",
                        "  - **ACTION REQUIRED**: Analyze carefully and prioritize actions that maximize branch coverage in the remaining time. Every decision counts!",
                    ]
                )
            else:
                seed_info_lines.append(
                    f"- Last *code branch* coverage increase: {mins_ago:.1f} minutes ago"
                )

        state_str = "\n".join(seed_info_lines) + "\n"

        global_coverage = Coverage.get_instance()
        index_path = global_coverage.generate_coverage_report()
        if index_path:
            state_str += "\n" + global_coverage.get_coverage_summary()

        return state_str

    def _build_prompt(self, tc_manager: TestCaseManager) -> None:
        """Build the prompt for the scheduler.

        First call: added as user prompt
        Subsequent calls: added as tool response to symbolic_exec tool

        Args:
            tc_manager: Test case manager
        """
        # Build prompt content
        prompt = ""

        # Add previous observation if available (from symbolic execution)
        if self.previous_observation:
            assert (
                self.last_symbolic_exec_tool_call_id is not None
            ), "Symbolic execution tool call ID is not set"
            prompt += f"--- Results from Symbolic Execution Engine ---\n{self.previous_observation}\n\n"

            self.previous_observation = None

        global_coverage = Coverage.get_instance()
        index_path = global_coverage.generate_coverage_report()
        if index_path and self.last_changed_files:
            logger.info(f"Coverage report updated: {index_path}")
            # Use last_changed_files to show coverage summary with diff trends
            prompt += "\n" + global_coverage.get_coverage_summary(
                self.last_changed_files
            )
            self.last_changed_files = None

        prompt += "\n\n" + self._get_current_testing_state(tc_manager)

        # First call: user prompt; subsequent calls: tool response
        if self.last_symbolic_exec_tool_call_id:
            # Remind to summarize this round
            prompt += f"\n\nSuccessfully completed Symbolic Execution. You may use query/report tools to review detailed results, then call `{RoundSummaryTool['function']['name']}` to summarize this round #{self.current_round}.\n\n"
            self.msg_thread.add_tool(
                unescape(prompt),
                name=SymbolicExecTool["function"]["name"],
                tool_call_id=self.last_symbolic_exec_tool_call_id,
            )
            self.last_symbolic_exec_tool_call_id = None
        else:
            self.msg_thread.add_user(unescape(prompt))

    def schedule(
        self,
        testcase_manager: TestCaseManager,
    ) -> tuple[int, str, dict[str, tuple[int, Usage]], MessageThread]:
        """
        Args:
            - testcase_manager: test case manager
        Returns:
            - selected_test_case_id: the ID of the selected test case
            - goal: the goal for symbolic execution engine
            - usage_details: usage details for each tool
            - msg_thread: message thread for debugging
        """
        logger.info("Selecting test case using LLM STRATEGY")

        self._build_prompt(testcase_manager)

        msg_thread = self.msg_thread

        selected_test_case_id = None
        goal = None

        # Define available tools
        available_tools = [
            SymbolicExecTool,
            ThinkingTool,
            SeedQueryTool,
            CoverageReportReaderTool,
            RoundSummaryTool,
        ]

        afl_runner = get_afl_runner_instance()
        if afl_runner is not None:
            available_tools.append(AflRunnerTool)
        else:
            logger.warning("AFL runner not available. 'run_afl_fuzzer' tool disabled.")

        current_think_attempts = 0
        current_seed_query_attempts = 0
        current_cov_report_attempts = 0

        usage_details: dict[str, tuple[int, Usage]] = init_agent_usage_details()
        last_call: list[str] = ["INITIAL"]

        while selected_test_case_id is None:
            # Call model with tools support
            response_content, response_tool_calls, usage = common.SELECTED_MODEL.call(
                msg_thread.to_msg(),
                temperature=SCHEDULING_TEMPERATURE,
                tools=available_tools,
            )

            update_usage_details(usage_details, last_call, get_usage_input_part(usage))
            last_call = []

            logger.info("Scheduling agent response: \n{}", response_content)

            # Add model's response to the message thread
            msg_thread.add_model(response_content, response_tool_calls)

            # Check if we have tool calls to process
            if response_tool_calls:

                # Process each tool call
                for tool_call in response_tool_calls:
                    function_name = tool_call.get("function").get("name")
                    tool_call_id = tool_call.get("id")
                    last_call.append(function_name)

                    logger.info(f"Scheduling agent calling tool `{function_name}`")
                    observation = None

                    # Parse arguments
                    args = parse_tool_arguments(tool_call)

                    if args is None:
                        observation = "Failed to parse tool call arguments."
                    else:
                        # Process each type of tool call
                        if function_name == ThinkingTool["function"]["name"]:
                            observation = process_thinking_tool(args.get("reasoning"))
                            current_think_attempts += 1
                            if current_think_attempts >= MAX_TOOL_CALL_ATTEMPTS:
                                # Avoid removing tools for better caching
                                observation += f"\nMax `{ThinkingTool['function']['name']}` tool attempts reached. Please proceed based on current information. DO NOT make any more thinking attempts!"
                                logger.warning(
                                    f"{current_think_attempts} `{ThinkingTool['function']['name']}` tool attempts: max allowed is {MAX_TOOL_CALL_ATTEMPTS}"
                                )
                            elif current_think_attempts >= MAX_TOOL_CALL_ATTEMPTS / 2:
                                observation += f"\n\n Note: {MAX_TOOL_CALL_ATTEMPTS - current_think_attempts} `{ThinkingTool['function']['name']}` tool attempts left before resetting. Use them wisely!"

                        elif function_name == SeedQueryTool["function"]["name"]:
                            logger.info(f"Seed query tool called with args: {args}")
                            observation = process_seed_query(
                                args.get("filepath"),
                                args.get("start_line"),
                                args.get("end_line"),
                                testcase_manager,
                                args.get("num_seeds"),
                            )
                            current_seed_query_attempts += 1
                            if current_seed_query_attempts >= MAX_TOOL_CALL_ATTEMPTS:
                                # Avoid removing tools for better caching
                                observation += f"\nMax `{SeedQueryTool['function']['name']}` tool attempts reached. Please proceed based on current information. DO NOT make any more seed query attempts!"
                                logger.warning(
                                    f"{current_seed_query_attempts} `{SeedQueryTool['function']['name']}` tool attempts: max allowed is {MAX_TOOL_CALL_ATTEMPTS}"
                                )
                            elif (
                                current_seed_query_attempts
                                >= MAX_TOOL_CALL_ATTEMPTS / 2
                            ):
                                observation += f"\n\n Note: {MAX_TOOL_CALL_ATTEMPTS - current_seed_query_attempts} `{SeedQueryTool['function']['name']}` tool attempts left before resetting. Use them wisely!"

                        elif (
                            function_name
                            == CoverageReportReaderTool["function"]["name"]
                        ):
                            logger.info(
                                f"Coverage report reader tool called with args: {args}"
                            )
                            global_coverage = Coverage.get_instance()
                            observation = process_coverage_report_read(
                                args.get("path"),
                                global_coverage.report_output_dir,
                                global_coverage.project_dir,
                                max_length=50000,  # 50k characters limit
                            )
                            current_cov_report_attempts += 1
                            if current_cov_report_attempts >= MAX_TOOL_CALL_ATTEMPTS:
                                # Avoid removing tools for better caching
                                observation += f"\nMax `{CoverageReportReaderTool['function']['name']}` tool attempts reached. Please proceed based on current information. DO NOT make any more coverage report read attempts!"
                                logger.warning(
                                    f"{current_cov_report_attempts} `{CoverageReportReaderTool['function']['name']}` tool attempts: max allowed is {MAX_TOOL_CALL_ATTEMPTS}"
                                )
                            elif (
                                current_cov_report_attempts
                                >= MAX_TOOL_CALL_ATTEMPTS / 2
                            ):
                                observation += f"\n\n Note: {MAX_TOOL_CALL_ATTEMPTS - current_cov_report_attempts} `{CoverageReportReaderTool['function']['name']}` tool attempts left before resetting. Use them wisely!"

                        elif function_name == SymbolicExecTool["function"]["name"]:
                            observation, seed_result, goal_result = (
                                process_symbolic_exec_seed(
                                    args.get("seed_id"),
                                    list(testcase_manager.get_all_test_case_ids()),
                                    args.get("goal"),
                                )
                            )

                            if seed_result is not None:
                                goal = goal_result
                                # Handle test case ID (integer)
                                if isinstance(seed_result, int):
                                    selected_test_case_id = seed_result
                                    self.last_symbolic_exec_tool_call_id = tool_call_id

                                # Handle fuzzer seed (tuple: fuzzer_id, seed_id)
                                elif isinstance(seed_result, tuple):
                                    fuzzer_id, fuzzer_seed_id = seed_result
                                    logger.info(
                                        f"Adding fuzzer seed to queue: fuzzer_id={fuzzer_id}, seed_id={fuzzer_seed_id}"
                                    )

                                    try:  # Add to the testcase manager queue
                                        timeout = 10
                                        new_tc_id = (
                                            testcase_manager.add_fuzzer_seed_to_queue(
                                                fuzzer_id,
                                                fuzzer_seed_id,
                                                timeout,
                                                external_instr=True,
                                            )
                                        )
                                        if new_tc_id is not None:
                                            selected_test_case_id = new_tc_id
                                            self.last_symbolic_exec_tool_call_id = (
                                                tool_call_id
                                            )
                                            logger.info(
                                                f"Fuzzer seed added as test case ID: {new_tc_id}"
                                            )
                                        else:
                                            observation += "\nError: Failed to add fuzzer seed to queue (execution failed or timed out)."
                                            logger.error(
                                                "Failed to add fuzzer seed to queue"
                                            )
                                    except Exception as e:
                                        observation += f"\nError: Failed to add fuzzer seed to queue, error: {e}"
                                        logger.error(
                                            f"Error adding fuzzer seed to queue: {e}"
                                        )

                        elif function_name == AflRunnerTool["function"]["name"]:
                            logger.info(f"AFL runner called with args: {args}")

                            success, observation = process_afl_runner_tool(
                                timeout=args.get("timeout"),
                                action=args.get("action"),
                                src_seed_ids=args.get("src_seed_ids"),
                                testcase_manager=testcase_manager,
                            )

                            if not success:
                                # AFL failed - observation already contains error message
                                observation += "\nUnsuccessfully AFL fuzzing. Please fix and retry.\n"
                            else:
                                # AFL succeeded
                                observation += "\n\n" + self._get_current_testing_state(
                                    testcase_manager
                                )
                                logger.info(f"AFL fuzzer result:\n{observation}")

                                observation += f"\n\nSuccessfully completed AFL fuzzing. You may use query/report tools to review detailed results, then call `{RoundSummaryTool['function']['name']}` to summarize this round #{self.current_round}."

                        elif function_name == RoundSummaryTool["function"]["name"]:
                            logger.info(f"Round summary called with args: {args}")
                            is_valid, observation = process_round_summary(
                                summary=args.get("summary"),
                            )

                            if not is_valid:
                                # Summary validation failed - observation contains error message
                                observation += " Please try again with a valid summary."
                            else:
                                logger.debug(
                                    "Scheduling process message thread: {}", msg_thread
                                )

                                # Clean up message thread: remove auxiliary tool messages (think, query, coverage_report)
                                # Note: previous cache points are auto-cleared by clear_pre_cache_role in add_tool()
                                aux_tool_names = [
                                    ThinkingTool["function"]["name"],
                                    SeedQueryTool["function"]["name"],
                                    CoverageReportReaderTool["function"]["name"],
                                ]
                                removed = msg_thread.remove_tool_messages(
                                    aux_tool_names
                                )
                                if removed > 0:
                                    logger.debug(
                                        f"Removed {removed} auxiliary tool messages"
                                    )

                                # Reset all tool call counters after valid summary
                                observation += f"\n\n**Round {self.current_round} completed.**\n\nReady for next round #{self.current_round + 1}. All tool usage limits have been reset ({MAX_TOOL_CALL_ATTEMPTS} attempts each) and you can use them wisely to make informed decisions. The new decision should be based on the previous round's summary AS WELL AS the current testing state."
                                self.current_round += 1
                                current_think_attempts = 0
                                current_seed_query_attempts = 0
                                current_cov_report_attempts = 0

                    # For symbolic_exec tool, skip immediate response if test case ID has been selected
                    # in next iteration, the full execution results will be added as delayed response
                    if (
                        function_name == SymbolicExecTool["function"]["name"]
                        and selected_test_case_id is not None
                    ):
                        # Skip response for symbolic_exec only when test case is selected
                        # Response will be added later in _build_prompt() as delayed response
                        pass
                    else:
                        # Add response for all other tools, and for symbolic_exec when no test case selected
                        # Use 1h cache for summary (important milestone), 5m for others
                        use_1h_cache = (
                            function_name == RoundSummaryTool["function"]["name"]
                        )
                        msg_thread.add_tool(
                            observation,
                            name=function_name,
                            tool_call_id=tool_call_id,
                            to_cache=True,
                            clear_pre_cache_role=["tool", "assistant"],
                            cache_ttl="1h" if use_1h_cache else "5m",
                        )
            else:
                msg_thread.add_user(
                    "Please use the provided tools to achieve the goal.", to_cache=False
                )
                last_call.append("non_tool")

            update_usage_details(usage_details, last_call, get_usage_output_part(usage))

        # Return the solution
        return selected_test_case_id, goal, usage_details, msg_thread

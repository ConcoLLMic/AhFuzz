"""
Tool for providing the final selection in test case scheduling.
"""

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

_SELECTION_DESCRIPTION = """Use this tool to run symbolic reasoning with the selected seed for further exploration.

**When to use this tool:**
- When fuzzing shows diminishing returns (plateau in coverage growth)
- When targeting code protected by specific intricate constraints (magic numbers, checksums, format validations, etc.)
- When exploring new execution contexts (different command-line arguments, environment variables)

**You should select the most promising seed based on:**
1. Coverage potential - e.g., seeds that executed functions with low overall line coverage
2. Exploration balance - occasionally select less-frequently chosen seeds

**Your selection can be either:**
- Symbolic test case: INTEGER (0 to N-1) - the ID of the symbolic test case
- Fuzzer seed: STRING in format "fuzzer_id:seed_id" - the ID of the fuzzer seed (use *exact* name from seed query tool or other sources)


**IMPORTANT - Goal Specification:**
You must specify a HIGH-LEVEL goal to guide the symbolic execution engine. The goal should describe WHAT code region or functionality to target, NOT HOW to reach it. This would help the symbolic execution engine to understand the priority and direction of the exploration to better achieve your goal.

**Goal MUST be:**
- HIGH-LEVEL: Describe the target code region or functionality (file, module, function, or code block)
- CONCISE: A brief description of the exploration objective
- ACTIONABLE: Clear enough for the symbolic execution agent to understand the priority


The symbolic execution engine will analyze the code and derive constraints itself. Your job is to direct it to the RIGHT PLACE, not to tell it HOW to solve the constraints.

**Good goal examples (WHAT to target, at various granularities):**
- "Explore the low-coverage `authentication` module" (module-level)
- "Cover hard-to-reach branches in the `validate_input()` function" (function-level)
- "Trigger potential integer overflow in lines 200-205 of arithmetic.c" (region-level)
- "Test the rarely executed validation logic in auth.cpp" (functionality-level)

**Bad goal examples (too specific or vague):**
- "Set buffer[0]=0x42 and buffer[1]=0x52 to trigger magic header" (too specific - includes constraints)
- "Explore some branches" (too vague, no target specified)
- "Cover more code" (too vague, not actionable)
- "Test the program" (too vague, too general)

**Examples:**
- seed_id: 42 (Integer, symbolic test case)
  goal: "Cover uncovered branches in the parser module"
- seed_id: "0:id:000123,src:000000,op:havoc" (String, fuzzer seed)
  goal: "Explore the low-coverage debug validation logic in debug_checker.cpp"
"""

# Define the selection tool
SymbolicExecTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="run_symbolic_execution",
        description=_SELECTION_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "seed_id": {
                    "description": "The ID of the seed to select. Can be either an integer (for test cases) or a string in format 'fuzzer_id:seed_id' (for fuzzer seeds)",
                },
                "goal": {
                    "type": "string",
                    "description": "A HIGH-LEVEL exploration goal describing WHAT code region to target (module, file, function, or line range).",
                },
            },
            "required": ["seed_id", "goal"],
        },
    ),
)


def process_symbolic_exec_seed(
    seed_id: int | str | None,
    provided_tc_ids: list[int],
    goal: str | None = None,
) -> tuple[str, int | tuple[int, str] | None, str | None]:
    """
    Process the final seed selection (test case or fuzzer seed).

    Args:
        seed_id: The ID of the seed to select (integer for test case, "fuzzer_id:seed_id" for fuzzer seed)
        provided_tc_ids: List of valid test case IDs
        goal: The goal for the symbolic execution engine to achieve

    Returns:
        Tuple of (result message, selected_id, goal)
        - For test cases: selected_id is an integer
        - For fuzzer seeds: selected_id is a tuple (fuzzer_id, seed_id)
        - goal: The goal string for the symbolic execution
    """
    if seed_id is None:
        error_obs = "Error: `seed_id` is required. Please provide a valid seed ID."
        logger.trace(error_obs)
        return (
            error_obs,
            None,
            None,
        )

    if goal is None or not goal.strip():
        error_obs = "Error: `goal` is required. Please provide a clear goal for the symbolic execution."
        logger.trace(error_obs)
        return (
            error_obs,
            None,
            None,
        )

    # integer: test case ID
    if isinstance(seed_id, int):
        if seed_id not in provided_tc_ids:
            error_obs = f"Error: Test case ID {seed_id} is not in the list of provided test cases. Available test case IDs: {provided_tc_ids}"
            logger.trace(error_obs)
            return (
                error_obs,
                None,
                None,
            )

        logger.info("Test case ID selected: {}, goal: {}", seed_id, goal)
        return (
            f"Test case ID {seed_id} selected for symbolic execution with goal: {goal}",
            seed_id,
            goal,
        )

    # string: "fuzzer_id:seed_id"
    if isinstance(seed_id, str):
        if ":" not in seed_id:
            error_obs = f"Error: Invalid fuzzer seed format '{seed_id}'. Expected format: 'fuzzer_id:seed_id' (e.g., '0:id:000123')"
            logger.trace(error_obs)
            return (
                error_obs,
                None,
                None,
            )

        parts = seed_id.split(":", 1)
        try:
            fuzzer_id = int(parts[0])
            fuzzer_seed_id = parts[1]
        except (ValueError, IndexError):
            error_obs = f"Error: Invalid fuzzer seed format '{seed_id}'. Expected format: 'fuzzer_id:seed_id' (e.g., '0:id:000123')"
            logger.trace(error_obs)
            return (
                error_obs,
                None,
                None,
            )

        logger.info(
            "Fuzzer seed selected: fuzzer_id={}, seed_id={}, goal={}",
            fuzzer_id,
            fuzzer_seed_id,
            goal,
        )
        return (
            f"Fuzzer seed '{fuzzer_seed_id}' from fuzzer #{fuzzer_id} selected for symbolic execution with goal: {goal}",
            (fuzzer_id, fuzzer_seed_id),
            goal,
        )

    error_obs = f"Error: Invalid seed_id type. Expected integer (test case) or string (fuzzer seed), got {type(seed_id).__name__}"
    logger.trace(error_obs)
    return (
        error_obs,
        None,
        None,
    )

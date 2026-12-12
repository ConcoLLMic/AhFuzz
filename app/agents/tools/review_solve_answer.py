"""
Tool for providing the final solution in concolic execution.
"""

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

from app.utils.utils import run_target

_SOLUTION_DESCRIPTION = """Use this tool to provide your REVIEW ANSWER to the previous solution.

Your review should:
1. Indicate whether the previous solution needs adjustment
2. When adjustment is NEEDED, provide:
   - A complete Python function `generate_seed_file()` that writes the concrete input values in file 'seed'
   - A command line to execute the program with the concrete values

The Python function must:
- Use the signature `def generate_seed_file()` that writes the concrete input values in file 'seed'
- Include all necessary imports and setup
- Use the concrete values you've generated that satisfy all constraints

The execution command must:
- Make use of the 'seed' file to execute the program
- Follow the same basic structure as the original execution, but with your solution values
"""

# Define the solution tool
ReviewSolveAnswerTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="review_answer",
        description=_SOLUTION_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "need_adjust": {
                    "type": "boolean",
                    "description": "Whether the previous solution needs adjustment",
                },
                "new_python_execution": {
                    "type": "string",
                    "description": "If the previous solution NEEDS adjustment, provide a new complete Python function (`def generate_seed_file()`) that writes the concrete input values in file 'seed'. Only required if need_adjust is TRUE.",
                },
                "new_execution_command": {
                    "type": "string",
                    "description": "If the previous solution NEEDS adjustment, provide the command line to execute the program with the concrete values. The command should make use of the 'seed' file. Only required if need_adjust is TRUE.",
                },
            },
            "required": ["need_adjust"],
        },
    ),
)


def process_review_solve_answer(
    need_adjust: bool | None,
    new_python_execution: str | None = None,
    new_execution_command: str | None = None,
) -> tuple[str, bool, str | None, str | None]:
    """
    Process the final solution.

    Args:
        need_adjust: Whether the previous solution needs adjustment
        new_python_execution: The new Python function to generate the concrete input file in 'seed'
        new_execution_command: The command that makes use of the 'seed' file to execute the program

    Returns:
        Tuple of (result message, need_adjust, new_python_execution or None, new_execution_command or None)
    """
    if not isinstance(need_adjust, bool):
        error_msg = "Error: `need_adjust` is not a boolean. Please provide a valid `need_adjust`."
        logger.trace(error_msg)
        return (
            error_msg,
            True,
            None,
            None,
        )  # need_adjust set to True but no new solution provided, so we will try again (guaranteed by upper layer)

    if not need_adjust:
        logger.info("Previous solution: NO ADJUSTMENT NEEDED")
        return (
            "NO ADJUSTMENT NEEDED acknowledged.",
            need_adjust,
            new_python_execution,
            new_execution_command,
        )
    else:
        if not new_python_execution:
            error_msg = "Error: New python execution function is required when previous solution needs adjustment."
            logger.trace(error_msg)
            return error_msg, need_adjust, None, None

        if not new_execution_command:
            error_msg = "Error: New execution command is required when previous solution needs adjustment."
            logger.trace(error_msg)
            return error_msg, need_adjust, None, None

        # Basic validation of the python execution
        if "def generate_seed_file" not in new_python_execution:
            error_msg = "Error: Python execution must contain a 'def generate_seed_file()' function."
            logger.trace(error_msg)
            return error_msg, need_adjust, None, None

        # Verify if the Python execution runs successfully using run_target
        result = run_target(
            new_execution_command, new_python_execution, timeout=2
        )  # we don't need to wait for the program to finish, just check if the Python execution is successful
        if not result["exec_success"]:
            assert result["exec_error"] is not None
            error_msg = (
                f"Running the given new solution failed, error: {result['exec_error']}"
            )
            logger.trace(error_msg)
            return error_msg, need_adjust, None, None

        else:
            logger.info("New solution accepted.")
            return (
                "New solution accepted.",
                need_adjust,
                new_python_execution,
                new_execution_command,
            )

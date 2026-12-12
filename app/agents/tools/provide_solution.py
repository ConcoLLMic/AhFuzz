"""
Tool for providing the final solution in concolic execution.
"""

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

from app.utils.utils import run_target

_SOLUTION_DESCRIPTION = """Use this tool to provide your FINAL solution to the path constraint. AVOID using other tools to provide the final solution.

Your solution should:
1. Indicate whether the constraints are satisfiable
2. When satisfiable, provide a complete Python seed generator (seed_generator) and an execution command (execution_command) that executes the program with the concrete values, specifically:
    - seed_generator: must be a complete Python function with the signature `def generate_seed_file()` that writes the concrete input values in file named exactly 'seed'. Please include all necessary imports and setup to make the function executable.
    - execution_command: must be the command line that executes the target program by making use of the 'seed' file. Note: (1) For the target program, use the EXACT same path to the target program as the original execution command. (2) For stdin input, also use the 'seed' file as source input using redirection "< seed".

Note:
- The Python seed generator and the execution command collectively should satisfy the given path constraint.
- The original execution harness (target program) must remain unchanged. Your modifications should be strictly limited to program inputs only, which may include stdin, command-line arguments, input files, environment variables, or any other external data sources.
"""

# Define the solution tool
SolutionTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="provide_solution",
        description=_SOLUTION_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "is_satisfiable": {
                    "type": "boolean",
                    "description": "Whether the path constraints are satisfiable",
                },
                "seed_generator": {
                    "type": "string",
                    "description": "The complete Python function (`def generate_seed_file()`) that writes the concrete input values in file 'seed'. Only required if `is_satisfiable` is true.",
                },
                "execution_command": {
                    "type": "string",
                    "description": "The command line to execute the program with arguments. Any input from file or stdin should be provided from the 'seed' file. Only required if `is_satisfiable` is true.",
                },
            },
            "required": ["is_satisfiable"],
        },
    ),
)


def process_solution(
    is_satisfiable: bool | None,
    seed_generator: str | None = None,
    execution_command: str | None = None,
) -> tuple[str, bool, str | None, str | None]:
    """
    Process the final solution.

    Args:
        is_satisfiable: Whether the constraints are satisfiable
        seed_generator: The Python function to generate the concrete input file in 'seed'
        execution_command: The command that makes use of the 'seed' file to execute the program

    Returns:
        Tuple of (result message, is_satisfiable, seed_generator or None, execution_command or None)

        A valid tuple of (is_satisfiable, seed_generator, execution_command) can only be (1) (False, None, None) or (2) (True, <seed_generator>, <execution_command>).
    """
    if not isinstance(is_satisfiable, bool):
        error_msg = "Error: `is_satisfiable` is not a boolean. Please provide a valid `is_satisfiable`."
        logger.trace(error_msg)
        return (
            error_msg,
            True,
            None,
            None,
        )  # we return True for is_satisfiable but no seed_generator, the upper layer will handle this and retry

    if not is_satisfiable:
        logger.info("Solution provided: UNSATISFIABLE")
        return "UNSATISFIABLE constraints acknowledged.", False, None, None

    if not seed_generator:
        error_msg = "Error: `seed_generator` is required when `is_satisfiable` is true."
        logger.trace(error_msg)
        return error_msg, True, None, None

    # Basic validation of the seed_generator
    if "def generate_seed_file" not in seed_generator:
        error_msg = "Error: `seed_generator` must contain a 'def generate_seed_file()' function."
        logger.trace(error_msg)
        return error_msg, True, None, None

    # Basic validation of the execution command
    # First check if execution_command is empty/None before using 'in' operator
    if not execution_command:
        error_msg = (
            "Error: Execution command is required when constraints are satisfiable."
        )
        logger.trace(error_msg)
        return error_msg, True, None, None

    if "seed" not in execution_command:
        error_msg = "Error: Execution command must use the 'seed' file."
        logger.trace(error_msg)
        return error_msg, True, None, None

    # Verify if the combination of seed_generator and execution_command runs successfully using run_target
    result = run_target(
        execution_command, seed_generator, timeout=2, save_seed_file=False
    )  # we don't need to wait for the program to finish, just check if the Python execution is successful
    if not result["exec_success"]:
        error_msg = f"Running the given solution failed, error: {result['exec_error']}"
        logger.trace(error_msg)
        return error_msg, True, None, None

    logger.info("Solution provided with `seed_generator` and `execution_command`")
    return "Solution accepted.", True, seed_generator, execution_command

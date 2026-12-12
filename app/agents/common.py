import html
import json
import re

from loguru import logger
from pydantic_xml import BaseXmlModel

from app.agents.states import ConcolicExecutionState

MAX_CODE_REQUEST_ATTEMPTS = (
    10  # Maximum allowed number of CodeRequest attempts in summarizer
)

MAX_TOOL_CALL_ATTEMPTS = (
    7  # Maximum allowed number of tool call attempts in scheduling agent each round
)

# pattern for instrumentation in the code
TRACE_PATTERN = r".*?(enter|exit)\s+([^\s]+)\s+(\d+).*?"

FILE_TRACE_PATTERN = r"\[([^\s\]]+)\]\s+(enter|exit)\s+([^\s]+)\s+(\d+)"  # use re.search or re.findall instead of re.match
# "[no_space_characters]" + "space" + "enter/exit" + "space" + "no_space_characters" + "space" + "number"

TOTAL_COST_FORMAT = "Total cost: {:.6f}"
SPLIT_COST_FORMAT_WITH_CHUNKS = "Total split cost: {:.6f}, input tokens: {}, output tokens: {}, cache read tokens: {}, cache write tokens: {}, split chunks: {}"
INSTRUMENTED_COST_FORMAT = "Total instrumented cost: {:.6f}, input tokens: {}, output tokens: {}, cache read tokens: {}, cache write tokens: {}"

TOTAL_COST_PATTERN = r".*Total cost: ([\d.]+)"
SPLIT_COST_PATTERN = r"(?i).*Total split cost: ([\d.]+), input tokens: (\d+), output tokens: (\d+)(?:, cache read tokens: (\d+), cache write tokens: (\d+))?.? Split chunks:[\s]*(.+)"
INSTRUMENTED_COST_PATTERN = r"(?i).*Total instrumented cost: ([\d.]+), input tokens: (\d+), output tokens: (\d+)(?:, cache read tokens: (\d+), cache write tokens: (\d+))?"


CONCOLIC_EXECUTION_STATE = None


def set_concolic_execution_state(state: ConcolicExecutionState):
    global CONCOLIC_EXECUTION_STATE
    CONCOLIC_EXECUTION_STATE = state


def get_concolic_execution_state() -> ConcolicExecutionState:
    global CONCOLIC_EXECUTION_STATE
    return CONCOLIC_EXECUTION_STATE


class Instructions(
    BaseXmlModel, tag="instructions"  # pyright: ignore[reportCallIssue]
):
    instructions: str


class ExecutionInformation(
    BaseXmlModel, tag="execution_information"  # pyright: ignore[reportCallIssue]
):
    execution_information: str


class CoveredLines(
    BaseXmlModel, tag="covered_lines"  # pyright: ignore[reportCallIssue]
):
    covered_lines: str


class SeedFileGenerator(
    BaseXmlModel, tag="seed_file_generator"  # pyright: ignore[reportCallIssue]
):
    seed_file_generator: str


class SourceCode(BaseXmlModel, tag="source_code"):  # pyright: ignore[reportCallIssue]
    source_code: str


class FilePath(BaseXmlModel, tag="file_path"):  # pyright: ignore[reportCallIssue]
    file_path: str


class NewExecutionInformation(
    BaseXmlModel, tag="new_execution_information"  # pyright: ignore[reportCallIssue]
):
    new_execution_information: str


class NewSeedFileGenerator(
    BaseXmlModel, tag="new_seed_file_generator"  # pyright: ignore[reportCallIssue]
):
    new_seed_file_generator: str


class NewExecutionTrace(
    BaseXmlModel, tag="new_execution_trace"  # pyright: ignore[reportCallIssue]
):
    new_execution_trace: str


class ExecutionTrace(
    BaseXmlModel, tag="execution_trace"  # pyright: ignore[reportCallIssue]
):
    execution_trace: str


class TargetPathConstraint(
    BaseXmlModel, tag="target_path_constraint"  # pyright: ignore[reportCallIssue]
):
    target_path_constraint: str


class TestCaseInformation(
    BaseXmlModel, tag="test_case_information"  # pyright: ignore[reportCallIssue]
):
    test_case_information: str


class PathConstraint(
    BaseXmlModel, tag="path_constraint"  # pyright: ignore[reportCallIssue]
):
    path_constraint: str


class SeedSource(BaseXmlModel, tag="seed_source"):  # pyright: ignore[reportCallIssue]
    seed_source: str


class TargetLines(BaseXmlModel, tag="target_lines"):  # pyright: ignore[reportCallIssue]
    target_lines: str


class TestCaseId(BaseXmlModel, tag="seed_id"):  # pyright: ignore[reportCallIssue]
    test_case_id: str


class SrcTestCaseId(
    BaseXmlModel, tag="src_test_case_id"  # pyright: ignore[reportCallIssue]
):
    src_test_case_id: str


class FunctionCallChain(
    BaseXmlModel, tag="function_call_chain"  # pyright: ignore[reportCallIssue]
):
    function_call_chain: str


class HistoricalInformation(
    BaseXmlModel, tag="historical_information"  # pyright: ignore[reportCallIssue]
):
    historical_information: str


class ExampleUserInput(
    BaseXmlModel, tag="example_user_input"  # pyright: ignore[reportCallIssue]
):
    example_user_input: str


class ExampleInstrumentedCode(
    BaseXmlModel, tag="example_instrumented_code"  # pyright: ignore[reportCallIssue]
):
    example_instrumented_code: str


class InstrumentedCode(
    BaseXmlModel, tag="instrumented_code"  # pyright: ignore[reportCallIssue]
):
    instrumented_code: str


class FunctionInfo(
    BaseXmlModel, tag="function_info"  # pyright: ignore[reportCallIssue]
):
    function_info: str


class ExampleAssistantOutput(
    BaseXmlModel, tag="example_assistant_output"  # pyright: ignore[reportCallIssue]
):
    example_assistant_output: str


class SourceCodeToInstrument(
    BaseXmlModel, tag="source_code_to_instrument"  # pyright: ignore[reportCallIssue]
):
    source_code_to_instrument: str


class UpdatedCode(BaseXmlModel, tag="updated_code"):  # pyright: ignore[reportCallIssue]
    updated_code: str


class TargetBranch(
    BaseXmlModel, tag="target_branch"  # pyright: ignore[reportCallIssue]
):
    target_branch: str


class AlreadySelectedBranchButNotReached(
    BaseXmlModel,
    tag="already_selected_branch_but_not_reached",  # pyright: ignore[reportCallIssue]
):
    already_selected_branch_but_not_reached: str


class Goal(BaseXmlModel, tag="goal"):  # pyright: ignore[reportCallIssue]
    goal: str


class ResponseParseException(Exception):
    pass


def extract_between_tags(
    tag: str, string: str, strip: bool = False, use_unescape: bool = True
) -> list[str]:
    """
    https://github.com/anthropics/anthropic-cookbook/blob/main/misc/how_to_enable_json_mode.ipynb
    """
    if use_unescape:
        string = html.unescape(string)

    ext_list = re.findall(f"<{tag}>(.+?)</{tag}>", string, re.DOTALL)
    if strip:
        ext_list = [e.strip() for e in ext_list]
    if len(ext_list) == 0:
        raise ResponseParseException(f"Failed to extract from tag <{tag}>")
    return ext_list


def filter_instr_print(stderr_str: str) -> str:
    filtered_stderr = ""
    for line in stderr_str.split("\n"):
        # replace FILE_TRACE_PATTERN with ""
        line = re.sub(FILE_TRACE_PATTERN, "", line.strip())
        if line.strip():
            filtered_stderr += line + "\n"
    return filtered_stderr


def wrap_between_tags(tag: str, string: str) -> str:
    return f"<{tag}>{string}</{tag}>"


def parse_tool_arguments(tool_call: dict) -> dict:
    """Parse tool call arguments to extract JSON data."""
    args = tool_call.get("function", {}).get("arguments", {})
    if isinstance(args, str):

        try:
            return json.loads(args)
        except json.JSONDecodeError:
            logger.error(f"Failed to parse tool call arguments: {args}")
            # Raise the exception instead of continuing
            raise RuntimeError(f"Failed to parse tool call arguments: {args}")
    return args


def delete_instrumentation_comments(
    source_code: dict[int, str], comment_token: str
) -> dict[int, str]:
    lines = [source_code[i] for i in range(1, len(source_code) + 1)]

    while lines and lines[-1].strip() == "":
        lines.pop()

    while (
        lines
        and lines[-1].strip().startswith(comment_token)
        and (
            "Total cost" in lines[-1]
            or "Total split cost" in lines[-1]
            or "Total instrumented cost" in lines[-1]
        )
    ):
        lines.pop()

    return {i + 1: lines[i] for i in range(len(lines))}


def delete_instrumentation_from_code(
    instrumented_code: dict[int, str], comment_token: str
) -> dict[int, str]:
    """
    Delete instrumentation logging statements from the code.
    """
    instrumented_code = delete_instrumentation_comments(
        instrumented_code, comment_token
    )
    original_code = {}
    original_code_lines = 1
    for _, line in instrumented_code.items():
        if not re.match(TRACE_PATTERN, line.strip()):
            original_code[original_code_lines] = line
            original_code_lines += 1
    return original_code

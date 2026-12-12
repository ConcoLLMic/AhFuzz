"""
Tool for querying seeds that cover specific lines in files.
"""

import os

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

from app.agents.common import (
    CoveredLines,
    ExecutionInformation,
    HistoricalInformation,
    TestCaseId,
    wrap_between_tags,
)
from app.agents.coverage import Coverage
from app.agents.testcase import TestCaseManager
from app.agents.trace import TraceCollector
from app.utils.utils import (
    _bytes_to_ascii,
    detect_language,
    find_matching_file,
    format_code,
    get_project_dir,
    load_code_from_file,
)


def _format_hexdump(data: bytes, bytes_per_line: int = 16) -> str:
    """Format bytes as hexdump with ASCII column (like xxd or hexdump -C)."""
    lines = []
    for i in range(0, len(data), bytes_per_line):
        chunk = data[i : i + bytes_per_line]
        # Hex part: space every 4 hex chars (2 bytes)
        hex_part = " ".join(
            chunk.hex()[j : j + 4] for j in range(0, len(chunk.hex()), 4)
        )
        # Pad hex part to fixed width for alignment (39 chars for 16 bytes)
        hex_part = hex_part.ljust(39)
        # ASCII part
        ascii_part = _bytes_to_ascii(chunk)
        lines.append(f"{hex_part} | {ascii_part}")
    return "\n".join(lines)


def _format_seed_content(content: bytes, max_len: int = 4096) -> str:
    """
    Format seed content for display.

    Strategy:
    - Try to decode as UTF-8 text first (for text files)
    - If decoding fails, use hexdump + ASCII format (for binary files)
    """
    # Try to decode as text
    try:
        text_content = content.decode("utf-8")
        # Successfully decoded as text
        truncated = len(text_content) > max_len
        if truncated:
            text_slice = text_content[:max_len]
            # Escape backticks to avoid breaking markdown
            text_slice = text_slice.replace("`", "\\`")
            return f"```\n{text_slice}\n... (truncated, {len(text_content)} chars total)\n```"
        else:
            text_content = text_content.replace("`", "\\`")
            return f"```\n{text_content}\n```"
    except UnicodeDecodeError:
        pass

    # Binary content - use hexdump format
    # Each line is ~57 chars (39 hex + 3 separator + 16 ascii), so max_len // 60 lines
    max_bytes = (max_len // 60) * 16  # Approximate bytes that fit in max_len chars
    truncated = len(content) > max_bytes
    content_slice = content[:max_bytes] if truncated else content

    hexdump = _format_hexdump(content_slice)

    if truncated:
        return f"```\n{hexdump}\n... (truncated, {len(content)} bytes total)\n```"
    else:
        return f"```\n{hexdump}\n```"


def _format_covered_lines_in_range(
    filepath: str,
    start_line: int,
    end_line: int,
    covered_lines_in_range: set[int],
) -> str:
    """
    Format the covered lines within the given range.

    Args:
        filepath: Relative path to the file
        start_line: Starting line number
        end_line: Ending line number
        covered_lines_in_range: Set of covered line numbers within [start_line, end_line]

    Returns:
        Formatted code string showing line numbers, coverage status, and code content (like the result of code_request tool)
    """
    # Load file content
    absolute_filepath = os.path.join(get_project_dir(), os.path.normpath(filepath))
    source_code = load_code_from_file(absolute_filepath)
    assert end_line <= len(
        source_code
    ), f"End line {end_line} is greater than the number of lines in file {absolute_filepath} ({len(source_code)})"

    # Detect language
    source_language = detect_language(absolute_filepath)

    # Create coverage dictionary for the specified range: line number -> 1 (covered) or 0 (not covered)
    line2cov = {
        line_num: 1 if line_num in covered_lines_in_range else 0
        for line_num in range(start_line, end_line + 1)
    }

    # Format using format_code
    formatted_code = format_code(
        source_code,
        source_language,
        numbered=True,
        qouted=True,
        range=(start_line, end_line),
        line2cov=line2cov,
        numbering_style="prefix",
    )

    # Count covered lines within the given range
    covered_count = len(covered_lines_in_range)
    total_count = end_line - start_line + 1

    result = f"Covered {covered_count}/{total_count} lines in the specified range [{start_line}-{end_line}]:\n"
    result += "('+' = covered by this seed, '-' = not covered by this seed)\n\n"
    result += formatted_code

    return result


_SEED_QUERY_DESCRIPTION = f"""Use this tool to find seeds (test cases or fuzzer seeds) that cover specific lines in a file.

This tool helps you identify which seeds execute and cover particular code regions, allowing you to:
1. Find existing symbolic or fuzzer seeds that reach specific code locations
2. Understand which test cases cover lines near your target branch
3. Identify potential parent seeds for mutation

It searches for seeds that cover AT LEAST ONE line in the specified range and returns the basic information of the seeds (sorted by coverage, with seeds covering more lines listed first):
- {TestCaseId.__xml_tag__}: The ID of the seed
- {ExecutionInformation.__xml_tag__}: The execution command of the target program when executing the seed
- {CoveredLines.__xml_tag__}: Shows which lines within the given range are covered by this seed, along with the actual code content
- {HistoricalInformation.__xml_tag__} [Optional, only for symbolic seeds]: A list of boolean values, where True indicates a successful seed selection, False indicates a failed seed selection. Here the "successful" means that using this seed as a parent for generating new test cases, either by symbolic execution or fuzzing, led to new code coverage, while "failed" means it did not. The last element in the list is the most recent result. The length of the list is the number of times this seed has been selected -- empty means it has never been selected yet.
- Seed generator [Optional, only for symbolic seeds]: The Python code that generates this seed
- Seed content [Optional, only for fuzzer seeds]: The actual content of the fuzzer seed file (text if printable, repr() if binary, truncated to 2048 chars)

You can optionally specify the number of seeds to return (default is 1, maximum is 5). If there are fewer seeds available than requested, all available seeds will be returned.

Note: It is NOT guaranteed that the found seeds cover ALL lines in the specified range -- the returned seeds may only cover a subset of the lines. So it would be better that the given line range is specific. For example, if you want to find a seed that satisfies a specific `if` condition, you should provide the line range of the body of the `if` condition.

Examples of when to use this tool:
- When you want to find a seed that reaches a specific function or code block
- When you need to identify which existing test cases cover lines near your target
- When planning to mutate from a seed that reaches a particular location
"""

# Define the seed query tool
SeedQueryTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="query_for_seed",
        description=_SEED_QUERY_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "description": "Relative path to the file (relative to project root)",
                },
                "start_line": {
                    "type": "integer",
                    "description": "Starting line number (inclusive)",
                },
                "end_line": {
                    "type": "integer",
                    "description": "Ending line number (inclusive)",
                },
                "num_seeds": {
                    "type": "integer",
                    "description": "Number of seeds to return (default: 1, maximum: 5). If more seeds are available, they will be ranked by coverage (seeds covering more lines first).",
                    "minimum": 1,
                    "maximum": 5,
                },
            },
            "required": ["filepath", "start_line", "end_line"],
        },
    ),
)


def process_seed_query(
    filepath: str | None,
    start_line: int | None,
    end_line: int | None,
    testcase_manager: TestCaseManager,
    num_seeds: int | None = None,
) -> str:
    """
    Process seed query by finding seeds that cover the specified line range.

    Args:
        filepath: Relative path to the file
        start_line: Starting line number (inclusive)
        end_line: Ending line number (inclusive)
        testcase_manager: TestCaseManager instance to search through
        num_seeds: Number of seeds to return (default: 1, maximum: 5)

    Returns:
        Formatted information about the seeds, or error message
    """

    logger.info(
        f"Processing seed query call: filepath={filepath}, start_line={start_line}, end_line={end_line}, num_seeds={num_seeds}"
    )

    # Validate and set default for num_seeds (clamp between 1 and 5)
    num_seeds = 1 if num_seeds is None else max(1, min(5, num_seeds))

    # Validate inputs
    if filepath is None or filepath == "":
        error_obs = "Error: `filepath` is required and cannot be empty."
        logger.trace(error_obs)
        return error_obs

    if start_line is None or end_line is None:
        error_obs = "Error: Both `start_line` and `end_line` are required."
        logger.trace(error_obs)
        return error_obs

    # Normalize filepath
    filepath = os.path.normpath(filepath)

    # Try to find matching file (supports partial path matching)
    project_dir = get_project_dir()
    matched_path, candidates = find_matching_file(filepath, project_dir)

    if matched_path is None:
        if len(candidates) == 0:
            error_obs = f"Error: File '{filepath}' not found. Please ensure the file exists in the project directory and use LEGAL file path RELATIVE to project root '{project_dir}'."
            logger.trace(error_obs)
            return error_obs
        else:
            # Multiple matches found
            candidates_str = "\n".join(f"  - {c}" for c in candidates)
            error_obs = f"Error: Multiple files match '{filepath}'. Please specify the full path:\n{candidates_str}"
            logger.trace(error_obs)
            return error_obs

    # Update filepath to the matched path
    original_filepath = filepath
    filepath = matched_path

    observation = ""

    # Notify user if we resolved a partial path
    if original_filepath != filepath:
        observation += f"Resolved '{original_filepath}' to '{filepath}'.\n"

    if start_line > end_line:
        start_line, end_line = end_line, start_line
        observation += f"Start line {start_line} is greater than end line {end_line}. I have swapped them."

    # Check global coverage
    global_coverage = Coverage.get_instance()
    file_coverage: TraceCollector | None = global_coverage.get_file_coverage(filepath)
    if file_coverage is None:
        error_obs = f"Error: File '{filepath}' not found. Please ensure the file exists in the project directory and use LEGAL file path RELATIVE to project root '{get_project_dir()}'."
        logger.trace(error_obs)
        return error_obs

    total_lines = file_coverage.get_real_line_size()
    if start_line > total_lines:
        observation += f"Error: Start line {start_line} is invalid. Total number of lines in file '{filepath}' is {total_lines}."
        logger.trace(observation)
        return observation
    if end_line > total_lines:
        observation += f"I have clipped {end_line} to {total_lines}, which is the total number of lines in file '{filepath}'."
        end_line = total_lines

    logger.info(
        f"Seed query for file {filepath}:{start_line}-{end_line}, max {num_seeds} seeds to return"
    )

    covered_times = sum(
        file_coverage.get_line_covered_times(line)
        for line in range(start_line, end_line + 1)
    )
    if covered_times == 0:
        logger.debug(
            f"Lines {start_line}-{end_line} are not covered in global coverage"
        )
        observation += (
            f"No seed found that covers lines {start_line}-{end_line} in file '{filepath}'.\n\n"
            f"There are two possible reasons:\n"
            f"  1. These lines exist but are not executable (e.g., comments, blank lines). You can check the file content to confirm this if you haven't done so yet.\n"
            f"  2. These lines are executable but have not been covered by any symbolic or fuzzer seed yet."
        )
        logger.info(observation)
        return observation

    # At this point, seeds exist according to global coverage

    # Search in both symbolic test case queue and fuzzer seed queues
    tc_results = testcase_manager.find_testcase_covering_line_range(
        filepath, start_line, end_line
    )

    fuzzer_results = testcase_manager.find_fuzzer_seed_covering_line_range(
        filepath, start_line, end_line
    )

    # Combine and sort all results by coverage
    all_seeds: list[tuple[str, str, str, set[int], str | None, str | None]] = (
        []
    )  # (type, id, exec_cmd, covered_lines, historical_info, seed_file_code)

    for tc, covered_lines_in_range in tc_results:
        all_seeds.append(
            (
                "Symbolic",
                str(tc.id),
                tc.exec_cmd,
                covered_lines_in_range,
                str(tc.successful_generation_flags),
                tc.seed_file_code,
            )
        )

    for fuzzer_id, seed_id, covered_lines_in_range in fuzzer_results:
        fs_manager = testcase_manager.get_fuzzer_seed_manager(fuzzer_id)
        exec_cmd = fs_manager.get_exec_command()
        # Get fuzzer seed file content
        seed_content = None
        try:
            seed_file_path = fs_manager.get_seed_file_path(seed_id)
            if seed_file_path:
                with open(seed_file_path, "rb") as f:
                    seed_content = _format_seed_content(f.read())
        except Exception:
            pass
        all_seeds.append(
            (
                "Fuzzer",
                f"{fuzzer_id}:{seed_id}",
                exec_cmd,
                covered_lines_in_range,
                None,  # Fuzzer seeds don't have historical information
                seed_content,  # Fuzzer seed file content
            )
        )

    # Sort by coverage (most covered lines first)
    all_seeds.sort(key=lambda x: -len(x[3]))

    # Take top num_seeds
    selected_seeds = all_seeds[:num_seeds]

    if len(selected_seeds) == 0:
        # No seed found
        assert False, "Global coverage is inconsistent with seed search!"

    observation += f"Found {len(selected_seeds)} seed(s) that cover the specified line range (sorted by coverage, highest first):\n\n"

    for idx, (
        seed_type,
        seed_id,
        exec_cmd,
        covered_lines_in_range,
        historical_info,
        seed_file_code,
    ) in enumerate(selected_seeds, 1):
        if len(selected_seeds) > 1:
            observation += f"--- #{idx} (Seed Type: {seed_type}) ---\n\n"

        # Format covered lines
        covered_lines_info = _format_covered_lines_in_range(
            filepath, start_line, end_line, covered_lines_in_range
        )

        observation += wrap_between_tags(TestCaseId.__xml_tag__, seed_id) + "\n"
        observation += (
            wrap_between_tags(ExecutionInformation.__xml_tag__, exec_cmd) + "\n"
        )
        observation += (
            wrap_between_tags(CoveredLines.__xml_tag__, covered_lines_info) + "\n"
        )

        if seed_type == "Fuzzer":
            observation += "Note: The covered lines (in range) shown here may be a subset of the actual covered lines by this fuzzer seed.\n"
            # Add seed content for fuzzer seeds
            if seed_file_code is not None:
                observation += "Seed content:\n```\n"
                observation += seed_file_code
                observation += "\n```\n"
        else:
            # Symbolic seeds
            if historical_info is not None:
                observation += (
                    wrap_between_tags(
                        HistoricalInformation.__xml_tag__, historical_info
                    )
                    + "\n"
                )
            # Add seed generator code for symbolic seeds
            if seed_file_code is not None:
                observation += "Seed generator:\n```python\n"
                observation += seed_file_code.strip()
                observation += "\n```\n"

        if idx < len(selected_seeds):
            observation += "\n"

    logger.info(f"Seed query result:\n{observation}")

    return observation

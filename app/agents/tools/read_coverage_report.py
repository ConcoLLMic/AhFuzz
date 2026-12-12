"""
Tool for reading coverage reports.
"""

import os

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

_COVERAGE_REPORT_DESCRIPTION = """Use this tool to read coverage reports for specific files or directories.

This tool helps you understand detailed coverage information for specific parts of the codebase, allowing you to:
1. View line-by-line coverage for specific source files or overall coverage status for specific directories
2. Make informed decisions about which code regions to target next

Input "path" is relative to project root. It can be a file (e.g., "bc/main.c") or directory (e.g., "lib" or ".").

Examples of when to use this tool:
- When you want to see the coverage summary of different modules
- When you want to see detailed line coverage for a specific code file
- When you need to understand coverage patterns in a specific module
"""

# Define the coverage report reader tool
CoverageReportReaderTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="read_coverage_report",
        description=_COVERAGE_REPORT_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file or directory (relative to project root). Examples: 'bc/bc_main.c', 'lib', '', 'lib/number.c'",
                },
            },
            "required": ["path"],
        },
    ),
)


def _resolve_report_filename(path: str) -> str:
    """
    Convert a source file/directory path to its coverage HTML filename.

    This mimics the logic in CoverageReport._get_node_filename().

    Args:
        path: Path to file or directory (relative to project root)
        project_root: Project root directory

    Returns:
        HTML filename (e.g., "bc_bc_main.c.html", "lib_index.html")
    """
    if not path or path in (".", "/", ""):
        return "index.html"
    path = os.path.normpath(path).replace("\\", "/")
    path = path.strip("/")
    parts = path.split("/")
    is_file = "." in parts[-1] if parts else False
    if is_file:
        return "_".join(parts) + ".html"
    else:
        return "_".join(parts) + "_index.html"


def process_coverage_report_read(
    path: str | None,
    coverage_report_dir: str,
    project_root: str,
    max_length: int = 50000,
) -> str:
    """
    Process coverage report read request.

    Args:
        path: Path to file or directory (relative to project root)
        coverage_report_dir: Base directory containing coverage reports
        project_root: Project root directory
        max_length: Maximum length of content to return (in characters)

    Returns:
        Coverage report content or error message
    """
    # Validate input
    if path is None:
        path = ""

    path = path.strip()
    if ".." in path:
        error_obs = f"Error: Invalid path '{path}'. Path cannot contain '..'."
        logger.trace(error_obs)
        return error_obs

    actual_path = os.path.join(project_root, path)
    if not os.path.exists(actual_path):
        error_obs = f"Error: Path '{path}' does not exist in the project."
        logger.trace(error_obs)
        return error_obs

    html_filename = _resolve_report_filename(path)
    report_path = os.path.join(coverage_report_dir, html_filename)

    if not os.path.exists(report_path) or not os.path.isfile(report_path):
        error_obs = f"Error: Coverage report for '{path}' not found."
        logger.trace(error_obs)
        return error_obs

    logger.debug(f"Reading coverage report: {report_path}")

    # Read the file content
    try:
        with open(report_path, encoding="utf-8", errors="replace") as f:
            content: dict[int, str] = {}
            total_length = 0
            for index, line in enumerate(f, start=1):
                content[index] = line.rstrip("\n")
                total_length += len(line)
                if total_length > max_length:
                    content[index + 1] = "Content truncated due to length limit..."
                    break
        from app.utils.utils import format_code

        result = format_code(content, "html", numbered=False, qouted=True)
        return result

    except Exception as e:
        error_obs = f"Error: Failed to read coverage report '{html_filename}': {e}"
        logger.trace(error_obs)
        return error_obs

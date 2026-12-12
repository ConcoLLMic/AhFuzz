"""
Tool for summarizing each exploration round in the scheduling agent.
"""

from litellm import ChatCompletionToolParam, ChatCompletionToolParamFunctionChunk
from loguru import logger

_ROUND_SUMMARY_DESCRIPTION = """Use this tool to summarize the current exploration round after successfully running AFL fuzzing or Symbolic Execution.

**When to use:**
- Call this tool to conclude each exploration round (after AFL or Symbolic Execution completes). You may use query/report tools to review results before summarizing.
- A "round" is defined as one successful execution of either `run_afl_fuzzer` or `symbolic_execution`
- **Calling this tool resets all tool usage limits and (automatically) starts next round**

**Purpose:**
This summary serves as a record for future exploration. In subsequent rounds, you will receive all previous summaries to help you:
- Avoid repeating failed strategies
- Build upon successful approaches
- Track overall progress and patterns

**Content guidelines (keep it CONCISE and INFORMATIVE, no more than 10-15 sentences):**
- Goal & outcome: What you intended to achieve and whether it succeeded (success/partial/failed)
- Key insights: Why it worked/failed, any unexpected findings, or any other relevant insights
- Backlog: Note any other promising targets discovered but not yet explored (for future reference)

You may include any other relevant key points or omit points that aren't applicable. Avoid repeating detailed AFL/Symbolic Execution stats - they are already in message history.
"""

RoundSummaryTool = ChatCompletionToolParam(
    type="function",
    function=ChatCompletionToolParamFunctionChunk(
        name="make_round_summary",
        description=_ROUND_SUMMARY_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "Your summary of this exploration round.",
                },
            },
            "required": ["summary"],
        },
    ),
)


def process_round_summary(summary: str | None) -> tuple[bool, str]:
    """
    Process round summary tool.

    Args:
        summary: The round summary text

    Returns:
        Tuple of (is_valid, observation message)
    """
    if not summary or not summary.strip():
        err_obs = "Error: `summary` field is required and cannot be empty."
        logger.trace(err_obs)
        return (
            False,
            err_obs,
        )

    logger.info(f"Round summary recorded:\n{summary}")

    return (
        True,
        "Summary recorded. This will be available in future rounds to inform your decisions.",
    )

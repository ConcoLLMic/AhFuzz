import re

from loguru import logger

from app.agents.common import (
    FILE_TRACE_PATTERN,
    TRACE_PATTERN,
    delete_instrumentation_comments,
)
from app.utils.utils import (
    detect_language,
    format_code,
    get_comment_token,
    get_multiline_comment_tokens,
    load_code_from_file,
)

GLOBAL_BLOCK = ("Global", 0)
INSTRUMENT_BLOCK = ("Instrumentation", 0)


class TraceCollector:
    def __init__(self, file_path: str, external_instr: bool = False):
        """
        Args:
            file_path: The path to the source code file
            external_instr: Whether the file is instrumented externally (e.g. gcov)
        """
        import os

        assert os.path.isabs(file_path), f"File path must be absolute: {file_path}"
        self.file_path: str = file_path
        self.language: str = detect_language(self.file_path)
        self.comment_token: str = get_comment_token(self.language)
        self.multiline_comment_tokens: tuple[str, str] | tuple[None, None] = (
            get_multiline_comment_tokens(self.language)
        )
        self.external_instr: bool = external_instr
        self.line2code: dict[int, str] = load_code_from_file(self.file_path)
        if not self.external_instr:
            self.line2code = delete_instrumentation_comments(
                self.line2code, self.comment_token
            )

        self.begin_copyright_lines: int = self._count_copyright_comments()
        if self.begin_copyright_lines > 0:
            logger.info(
                f"There are {self.begin_copyright_lines} lines of copyright comments at the beginning of {self.file_path}"
            )

        self.size: int = len(self.line2code)
        ### Used for internal instrumentation
        self.line2blocks: dict[int, list[tuple[str, int]]] = {}
        self.block2cov: dict[tuple[str, int], int] = {}
        self.block2lines: dict[tuple[str, int], tuple[int, int]] = {}
        self.block2real_lines: dict[tuple[str, int], tuple[int, int]] = {}
        self.real_line2line: dict[int, int] = {}
        self.instrumentation_cnt: int = 0
        ### Used for external instrumentation
        self.real_line2cov: dict[int, int] = {i: 0 for i in range(1, self.size + 1)}
        #    real_line2lines = {i -> i}
        #    block2lines = {GLOBAL -> [1, size]}

        self._parse_source_code_to_blocks()

        # Use AST-based analysis for external instrumentation
        if self.external_instr:
            # Only attempt AST analysis for supported languages (C/C++)
            supported_ast_languages = {"c", "cpp", "c++", "cxx"}
            if (
                self.language is not None
                and self.language.lower() in supported_ast_languages
            ):
                try:
                    from app.agents.ast_analyzer import ASTAnalyzer

                    source_code = "\n".join(
                        self.line2code[i] for i in range(1, len(self.line2code) + 1)
                    )
                    self._ast_analyzer = ASTAnalyzer(source_code, self.language)
                    self._structural_info = self._ast_analyzer.analyze()
                except (ValueError, ImportError) as e:
                    # Gracefully handle unsupported languages (e.g., yacc, lex)
                    # or missing tree-sitter dependencies
                    logger.warning(
                        f"AST analysis not available for {self.file_path}: {e}. "
                        "Falling back to line-based coverage."
                    )
                    self._ast_analyzer = None
                    self._structural_info = None
            else:
                # Language not supported for AST analysis, use line-based coverage
                self._ast_analyzer = None
                self._structural_info = None
        else:
            self._structural_info = None

        self.summary: dict[int, str] = {}

        # check to ensure the mapping is correct
        for block in self.block2real_lines:
            real_line_start, real_line_end = self.block2real_lines[block]
            line_start, line_end = self.block2lines[block]
            assert line_start == self.real_line2line[real_line_start]
            assert line_end == self.real_line2line[real_line_end]

    @property
    def _executable_real_lines(self) -> set[int]:
        """
        Backward compatibility property for accessing executable lines.
        Returns executable lines from structural info if available.
        """
        if self._structural_info is not None:
            return self._structural_info.executable_lines
        return set()

    def _str_for_debug(self):
        _debug_str = ""
        # print all variables and their values (formatted)
        for var, value in vars(self).items():

            if isinstance(value, dict):
                _debug_str += f"==={var}===\n"
                for k, v in value.items():
                    _debug_str += f"{k}: {v}\n"
            else:
                _debug_str += f"*{var}*: {value}\n"
        return _debug_str

    def update_coverage(self, real_line_coverage: dict[int, int]) -> list[int]:
        """
        Update coverage information with the given line coverage.
        Return the list of newly covered line numbers.

        Note: If executable_lines is available (from tree-sitter AST analysis),
        only updates and counts lines that are in executable_lines. This ensures
        consistency with the coverage statistics denominator.
        """
        new_covered_line_numbers: list[int] = []
        executable_lines = self._executable_real_lines
        for real_line, cov in real_line_coverage.items():
            # Skip non-executable lines (when executable_lines is available)
            if executable_lines and real_line not in executable_lines:
                continue
            prev_cov = self.get_line_covered_times(real_line)
            self.real_line2cov[real_line] = prev_cov + cov
            if prev_cov == 0:
                new_covered_line_numbers.append(real_line)
        return sorted(new_covered_line_numbers)

    def get_real_line_size(self):
        return len(self.real_line2line)

    def get_function_real_lines(self, func_name: str) -> set[int]:
        """
        Get the real lines of a function.
        """
        function_real_lines = set()
        for block, lines in self.block2real_lines.items():
            if block[0] == func_name:
                function_real_lines.update(range(lines[0], lines[1] + 1))
        return function_real_lines

    def get_function_line_cov(self, func_name: str) -> tuple[int, int]:
        """
        Get the line coverage of a function.
        """
        real_line2cov = self.get_real_line_coverage()
        function_real_lines = self.get_function_real_lines(func_name)
        func_covered_lines = 0
        for real_line in function_real_lines:
            if real_line2cov[real_line] > 0:
                func_covered_lines += 1

        assert len(function_real_lines) > 0
        return (func_covered_lines, len(function_real_lines))

    def get_exec_block_cov(
        self, func_name: str, exec_block_ids: list[int]
    ) -> tuple[int, int]:
        """
        Get the block coverage of a function.
        """

        function_real_lines = self.get_function_real_lines(func_name)

        exec_lines = set()

        for real_line in function_real_lines:
            line = self.real_line2line[real_line]
            for block_id in exec_block_ids:
                if self.line2blocks[line][-1] == (func_name, block_id):
                    exec_lines.add(real_line)

        assert len(function_real_lines) > 0
        assert len(exec_lines) <= len(function_real_lines)
        return (len(exec_lines), len(function_real_lines))

    def _count_copyright_comments(self):
        """
        Delete copyright notice comment blocks from the beginning of the file.
        Handles consecutive comment blocks (multiline or single-line) from the start
        until the first line of actual code is met.

        Returns:
            int: Number of lines removed
        """
        lines = [self.line2code[i] for i in range(1, len(self.line2code) + 1)]

        # Skip leading empty lines
        current_line = 0
        max_lines_to_check = len(lines)

        while current_line < max_lines_to_check and not lines[current_line].strip():
            current_line += 1

        if current_line >= max_lines_to_check:
            return 0  # File is empty or only contains empty lines

        # Define copyright-related keywords to identify copyright notices
        copyright_keywords = [
            "copyright",
            "license",
            "redistribution",
            "permission",
            "author",
            "rights reserved",
            "copying",
            "licensed",
        ]

        def contains_copyright(text):
            """Check if text contains any copyright keywords"""
            return any(keyword in text.lower() for keyword in copyright_keywords)

        # End of the last comment block with copyright keywords
        last_copyright_block_end = -1

        # Process consecutive comment blocks
        while current_line < max_lines_to_check:
            stripped_line = lines[current_line].strip()

            if not stripped_line:  # Empty line, skip
                current_line += 1
                continue

            # Handle multiline comment blocks (/* */, """, etc.)
            if self.multiline_comment_tokens != (None, None):
                start_token, end_token = self.multiline_comment_tokens

                if stripped_line.startswith(start_token):
                    # Find the end of the multiline comment block
                    comment_block_start = current_line
                    comment_block_end = -1

                    # Handle the case where start and end are on the same line
                    if end_token in stripped_line[len(start_token) :]:
                        comment_block_end = current_line
                    else:
                        # Search for the end token
                        for i in range(current_line + 1, max_lines_to_check):
                            if end_token in lines[i]:
                                comment_block_end = i
                                break

                    # If we found a complete multiline comment block
                    if comment_block_end != -1:
                        # Check if it contains copyright information
                        comment_block = "\n".join(
                            lines[comment_block_start : comment_block_end + 1]
                        ).lower()

                        if contains_copyright(comment_block):
                            # Track this copyright block (without trailing empty lines)
                            last_copyright_block_end = comment_block_end
                            current_line = comment_block_end + 1
                            continue
                        else:
                            # No copyright keywords, stop scanning
                            break

            # Handle consecutive single-line comments
            if stripped_line.startswith(self.comment_token):
                # Find consecutive comment lines (not skipping empty lines)
                consecutive_comments_start = current_line
                consecutive_comments_end = current_line
                for i in range(current_line + 1, max_lines_to_check):
                    stripped_line = lines[i].strip()
                    if stripped_line and stripped_line.startswith(self.comment_token):
                        consecutive_comments_end = i
                    else:
                        break  # Empty line or not a comment, stop

                comment_block = "\n".join(
                    lines[consecutive_comments_start : consecutive_comments_end + 1]
                )

                if contains_copyright(comment_block):
                    # For single-line comments, don't include trailing empty lines
                    last_copyright_block_end = consecutive_comments_end
                    current_line = consecutive_comments_end + 1
                    continue
                else:
                    # No copyright keywords, stop scanning
                    break

            break  # Not a comment, stop

        # Return the line count
        return last_copyright_block_end + 1 if last_copyright_block_end != -1 else 0

    # Map source code line numbers to block IDs
    def _parse_source_code_to_blocks(self):

        # External instrumentation (e.g. gcov)
        if self.external_instr:
            self.block2lines[GLOBAL_BLOCK] = [1, self.size]
            self.block2real_lines[GLOBAL_BLOCK] = [1, self.size]
            self.real_line2line = {i: i for i in range(1, self.size + 1)}
            return

        # ConcoLLMic instrumentation
        block_id_stack: list[tuple[str, int]] = [GLOBAL_BLOCK]

        self.instrumentation_cnt = 0
        for i in range(1, self.size + 1):
            line = self.line2code[i]
            match = re.match(TRACE_PATTERN, line.strip())
            if match:
                self.instrumentation_cnt += 1
                action, func_name, bb_id = match.groups()
                block_id = (func_name, int(bb_id))
                self.line2blocks[i] = [INSTRUMENT_BLOCK]
                if action == "enter":
                    block_id_stack.append(block_id)
                    self.block2lines[block_id] = [
                        i + 1,
                        i + 1,
                    ]  # i+1 may still be an instrumentation comment, we will adjust it when finding the end of the block
                    self.block2real_lines[block_id] = [
                        i + 1 - self.instrumentation_cnt,
                        i + 1 - self.instrumentation_cnt,
                    ]
                else:
                    last_block_id = block_id_stack.pop()
                    if last_block_id != block_id:
                        logger.error(
                            "block ID mismatch at line {}:\nexpect {}, got {}",
                            i,
                            last_block_id,
                            block_id,
                        )
                    self.block2lines[block_id][1] = i - 1
                    self.block2real_lines[block_id][1] = self.block2lines[block_id][
                        1
                    ] - (self.instrumentation_cnt - 1)

                    # adjust the [start, end] of the block to skip nested instrumentation comments
                    new_start, new_end = self.block2lines[block_id]
                    while (
                        new_start < self.size
                        and new_start < new_end
                        and self.line2blocks[new_start][-1] == INSTRUMENT_BLOCK
                    ):
                        new_start += 1
                    while (
                        new_end > 1
                        and new_start < new_end
                        and self.line2blocks[new_end][-1] == INSTRUMENT_BLOCK
                    ):
                        new_end -= 1
                    self.block2lines[block_id] = [new_start, new_end]

                    if self.block2lines[block_id][1] < self.block2lines[block_id][0]:
                        logger.error(
                            "block {} end line {} is less than start line {}",
                            block_id,
                            self.block2lines[block_id][1],
                            self.block2lines[block_id][0],
                        )
            else:
                self.real_line2line[i - self.instrumentation_cnt] = i
                self.line2blocks[i] = block_id_stack.copy()

        # self.block2lines[GLOBAL_BLOCK] = [1, self.size]
        # assert self.real_line2line[self.size - self.instrumentation_cnt] == self.size
        # self.block2real_lines[GLOBAL_BLOCK] = [1, self.size - self.instrumentation_cnt]

    def get_line_covered_times(self, line_no: int) -> int:
        if self.external_instr:
            return self.real_line2cov.get(line_no, 0)
        else:
            return self.block2cov.get(self.line2blocks[line_no][-1], 0)

    def get_last_summary_as_code(self) -> str:
        return format_code(self.summary, self.language, numbered=False, qouted=True)

    def _get_display_path(self) -> str:
        """Get relative path for display purposes."""
        import os

        from app.utils.utils import get_project_dir

        if os.path.isabs(self.file_path):
            try:
                project_dir = get_project_dir()
                rel_path = os.path.relpath(self.file_path, project_dir)
                # Only use relative path if it's within project_dir
                if not rel_path.startswith(".."):
                    return rel_path
                else:
                    logger.warning(
                        f"The GCOV emitted absolute path '{self.file_path}' goes outside PROJECT_DIR '{project_dir}', using absolute path instead. This is likely a error setting up."
                    )
            except ValueError:
                # On Windows, relpath may fail if paths are on different drives
                pass
        return self.file_path

    def get_real_line_content(self, real_line_no: int) -> str:
        real_line_no = self.real_line2line.get(real_line_no, -1)
        return self.line2code.get(real_line_no, "")

    def get_real_line_coverage(self) -> dict[int, int]:
        if self.external_instr:
            return self.real_line2cov
        real_line2cov = {}
        for real_line_no in range(1, len(self.real_line2line) + 1):
            real_line2cov[real_line_no] = self.get_line_covered_times(
                self.real_line2line[real_line_no]
            )
        return real_line2cov

    # Update execution summary with the given execution trace, and return whether the coverage is updated
    def collect_trace(
        self,
        trace_str: str,
        target_lines: tuple[int, int] | tuple[None, None] = (None, None),
        add_coverage: bool = True,
    ) -> tuple[int, list[int], bool, str]:
        """
        Collect execution trace and update coverage summary.

        Args:
            trace_str: The execution trace
            target_lines: The target lines (real lines without instrumentation) to collect coverage
            add_coverage: Whether to add coverage information

        Returns:
            - The number of new covered lines
            - List of newly covered line numbers
            - Whether the target lines are covered (return True if target_lines is None)
            - The execution summary
        """
        target_lines_prev_cov = []
        if target_lines != (None, None):
            target_lines_prev_cov = [
                self.get_line_covered_times(self.real_line2line[line])
                for line in range(target_lines[0], target_lines[1] + 1)
            ]

        new_covered_lines = 0
        new_covered_line_contents: dict[int, str] = {}

        # Case 1: External instrumentation (e.g. gcov)
        # Format: line_no,line_no,line_no,...
        if self.external_instr:
            covered_real_lines: list[int] = list(map(int, trace_str.split(",")))
            covered_real_lines = sorted(covered_real_lines)
            executable_lines = self._executable_real_lines

            if add_coverage:
                for real_line in covered_real_lines:
                    # Skip non-executable lines (when executable_lines is available)
                    if executable_lines and real_line not in executable_lines:
                        continue
                    prev_cov = self.get_line_covered_times(real_line)
                    self.real_line2cov[real_line] = prev_cov + 1
                    # only count non-empty lines newly covered
                    if prev_cov == 0 and self.get_real_line_content(real_line).strip():
                        new_covered_lines += 1
                        new_covered_line_contents[real_line] = (
                            self.get_real_line_content(real_line)
                        )

                # sort for stable debug output
                new_covered_line_contents = dict(
                    sorted(new_covered_line_contents.items(), key=lambda x: x[0])
                )

                logger.debug(
                    "Newly covered code contents:\n{}",
                    (
                        "\n".join(
                            f"{real_line}: {new_covered_line_contents[real_line]}"
                            for real_line in new_covered_line_contents
                        )
                        if new_covered_line_contents
                        else "(no newly covered code)"
                    ),
                )

            # Build summary with clear 3-step logic:
            # Step 1: Start with executed lines (from gcov)
            # Step 2: Handle branch structures (fold unexecuted + show closing braces)
            # Step 3: Add relevant comments near displayed lines

            covered_set = set(covered_real_lines)
            structural_info = self._structural_info

            # Step 1 & 2: Determine which lines to display
            # - All executed lines
            # - Closing braces of executed branches
            # - Comments near displayed lines
            lines_to_display = self._build_display_lines(covered_set)

            # Generate summary with folding
            summary_list = self._generate_summary_with_folding(
                covered_set, lines_to_display, structural_info
            )

            summary_list = self._merge_unexecuted_comments(summary_list)

            self.summary = {
                1: f"{self.comment_token} {self._get_display_path()} ({self.size - self.instrumentation_cnt} lines total)"
            }
            self.summary.update(
                {i + 2: summary_list[i] for i in range(len(summary_list))}
            )

            if target_lines != (None, None):
                target_lines_cov = [
                    self.get_line_covered_times(line)
                    for line in range(target_lines[0], target_lines[1] + 1)
                ]
                covered_lines_count = sum(
                    1
                    for target_line_cov, target_line_prev_cov in zip(
                        target_lines_cov, target_lines_prev_cov
                    )
                    if target_line_cov > target_line_prev_cov
                )
                is_target_lines_covered = covered_lines_count > 0
            else:
                is_target_lines_covered = True

            return (
                new_covered_lines,
                list(new_covered_line_contents.keys()),
                is_target_lines_covered,
                self.get_last_summary_as_code(),
            )

        # Case 2: ConcoLLMic instrumentation
        # Format: TRACE_PATTERN (enter|exit) <function_name> <block_id>
        executed_blocks = get_executed_blocks(trace_str)
        if add_coverage:
            GLOBAL_BLOCK_first_covered = False
            for block in executed_blocks:
                prev_cov = self.block2cov.get(block, 0)
                self.block2cov[block] = prev_cov + 1
                if block == GLOBAL_BLOCK:
                    GLOBAL_BLOCK_first_covered = True if prev_cov == 0 else False
                    continue
                if prev_cov == 0:  # newly covered block
                    block_start_real_line = self.block2real_lines[block][0]
                    block_end_real_line = self.block2real_lines[block][1]
                    for real_line in range(
                        block_start_real_line,
                        block_end_real_line + 1,
                    ):
                        if (
                            self.get_real_line_content(
                                real_line
                            ).strip()  # only count non-empty lines
                            and self.line2blocks[self.real_line2line[real_line]][-1]
                            == block  # consider nested situations
                        ):
                            new_covered_lines += 1
                            assert real_line not in new_covered_line_contents
                            new_covered_line_contents[real_line] = self.line2code[
                                self.real_line2line[real_line]
                            ]
            if GLOBAL_BLOCK_first_covered:
                assert (
                    new_covered_lines > 0
                ), f"File {self.file_path} is newly covered but the count of newly covered lines is 0"

            # sort the dict new_covered_line_contents by the real line number
            new_covered_line_contents = dict(
                sorted(new_covered_line_contents.items(), key=lambda x: x[0])
            )

            logger.debug(
                "Newly covered code contents:\n{}",
                (
                    "\n".join(
                        f"{real_line}: {new_covered_line_contents[real_line]}"
                        for real_line in new_covered_line_contents
                    )
                    if new_covered_line_contents
                    else "(no newly covered code)"
                ),
            )

        summary_list = []
        visited_block = set()
        indent = ""
        for line_no in range(self.begin_copyright_lines + 1, self.size + 1):
            blocks = self.line2blocks[line_no].copy()
            code = self.line2code[line_no]
            match = re.match(r"^(\s*)", code)
            indent = match.group(1) if match else ""

            if blocks[-1] == INSTRUMENT_BLOCK:
                continue
            elif blocks[-1] == GLOBAL_BLOCK:
                summary_list.append(code)
                continue
            # Add a summary at the start of each block
            if blocks[-1] not in visited_block:
                visited_block.add(blocks[-1])

                skip_block = False
                # if any parent block is not executed, skip the current block (don't add a comment)
                for parent_block in blocks[:-1]:
                    if parent_block not in executed_blocks:
                        skip_block = True
                        break
                if skip_block:
                    continue
                # block_cov = self.block2cov.get(blocks[-1], 0)

                # Add comment for unexecuted lines
                if blocks[-1] not in executed_blocks:
                    start_line = self.block2lines[blocks[-1]][0]
                    end_line = self.block2lines[blocks[-1]][1]

                    real_start_line = self.block2real_lines[blocks[-1]][0]
                    real_end_line = self.block2real_lines[blocks[-1]][1]

                    lines_with_coverage = 0
                    total_real_lines = 0
                    for line in range(start_line, end_line + 1):
                        if not self.line2code[line].strip():
                            continue
                        if re.match(TRACE_PATTERN, self.line2code[line].strip()):
                            continue
                        total_real_lines += 1
                        if self.get_line_covered_times(line) > 0:
                            lines_with_coverage += 1

                    line_cov_ratio = lines_with_coverage / total_real_lines

                    unex_comment = f"{indent}{self.comment_token} unexecuted: ({real_start_line}-{real_end_line}), cov: {lines_with_coverage}/{total_real_lines} ({line_cov_ratio:.1%})"
                    summary_list.append(unex_comment)
            # Add source code for executed lines
            if blocks[-1] in executed_blocks:
                summary_list.append(code)

        # merge consecutive unexecuted comments
        merged_unex_comments = self._merge_unexecuted_comments(summary_list)
        summary_list = merged_unex_comments

        self.summary = {
            1: f"{self.comment_token} {self.file_path} ({self.size - self.instrumentation_cnt} lines total)"
        }
        self.summary.update({i + 2: summary_list[i] for i in range(len(summary_list))})

        if target_lines != (None, None):
            target_lines_cov = [
                self.get_line_covered_times(self.real_line2line[line])
                for line in range(target_lines[0], target_lines[1] + 1)
            ]

            # determine if any target lines are covered
            covered_lines_count = sum(
                1
                for target_line_cov, target_line_prev_cov in zip(
                    target_lines_cov, target_lines_prev_cov
                )
                if target_line_cov > target_line_prev_cov
            )
            is_target_lines_covered = covered_lines_count > 0
        else:
            is_target_lines_covered = True

        return (
            new_covered_lines,
            list(new_covered_line_contents.keys()),
            is_target_lines_covered,
            self.get_last_summary_as_code(),
        )

    def _find_containing_node(
        self, line: int, node_spans: dict[int, tuple[int, int, str]]
    ) -> tuple[int, int, str] | None:
        """
        Find the smallest AST node that contains the given line.

        Args:
            line: Line number to check
            node_spans: Dict of node spans from structural info

        Returns:
            (start_line, end_line, node_type) of containing node, or None
        """
        # Find all nodes that contain this line
        containing_nodes = []
        for _, (node_start, node_end, node_type) in node_spans.items():
            if node_start <= line <= node_end:
                # Calculate node size (prefer smallest/most specific node)
                size = node_end - node_start + 1
                containing_nodes.append((size, node_start, node_end, node_type))

        if not containing_nodes:
            return None

        # Return the smallest containing node (most specific)
        containing_nodes.sort()
        _, node_start, node_end, node_type = containing_nodes[0]
        return (node_start, node_end, node_type)

    def _create_unexecuted_comment(
        self, start_line: int, end_line: int, structural_info
    ) -> str | None:
        """
        Create unexecuted comment in existing format.
        Format: "// unexecuted: (23-26), cov: 0/2 (0%)"

        Args:
            start_line: Start of unexecuted span
            end_line: End of unexecuted span
            structural_info: For counting executable lines

        Returns:
            Comment string or None if no executable lines
        """
        first_line_content = self.get_real_line_content(start_line)
        indent = (
            re.match(r"^(\s*)", first_line_content).group(1)
            if first_line_content
            else ""
        )

        # Fallback: when structural_info is None (e.g., yacc/lex files),
        # use simple line-based counting
        if structural_info is None:
            # Count non-empty lines as "executable" for simple estimation
            total_lines = 0
            covered_lines = 0
            for line in range(start_line, end_line + 1):
                line_content = self.get_real_line_content(line).strip()
                if line_content:  # Non-empty line
                    total_lines += 1
                    if self.get_line_covered_times(line) > 0:
                        covered_lines += 1

            if total_lines == 0:
                return None

            cov_ratio = covered_lines / total_lines
            return (
                f"{indent}{self.comment_token} unexecuted: ({start_line}-{end_line}), "
                f"cov: {covered_lines}/{total_lines} ({cov_ratio:.1%})"
            )

        # With structural_info: count only truly executable lines for statistics
        executable_in_span = 0
        covered_in_span = 0

        for line in range(start_line, end_line + 1):
            if line in structural_info.executable_lines:
                executable_in_span += 1
                if self.get_line_covered_times(line) > 0:
                    covered_in_span += 1

        if executable_in_span == 0:
            return None  # No executable lines, skip comment

        # Preserve existing format
        cov_ratio = covered_in_span / executable_in_span
        return (
            f"{indent}{self.comment_token} unexecuted: ({start_line}-{end_line}), "
            f"cov: {covered_in_span}/{executable_in_span} ({cov_ratio:.1%})"
        )

    def _find_unexecuted_span_end(self, start_line: int, covered_set: set[int]) -> int:
        """
        Find end of consecutive unexecuted span.

        Args:
            start_line: Start of unexecuted span
            covered_set: Set of executed lines

        Returns:
            Last line of unexecuted span
        """
        end = start_line
        while end + 1 <= self.size and (end + 1) not in covered_set:
            end += 1
        return end

    def _build_display_lines(self, covered_set: set[int]) -> set[int]:
        """
        Build the set of lines to display in the summary.

        Clear 3-step logic:
        1. All executed lines (from gcov)
        2. Closing braces of executed branches
        3. Comments near displayed lines

        Args:
            covered_set: Set of executed line numbers
            structural_info: AST structural information

        Returns:
            Set of line numbers to display
        """
        structural_info = self._structural_info
        lines_to_display = set(covered_set)  # Step 1: Start with executed lines

        if structural_info is None:
            return lines_to_display

        # Step 2: Add closing braces of executed branches
        # For each closing brace, check if its opening brace (or condition) was executed
        for close_line, open_line in structural_info.closing_braces.items():
            if open_line in covered_set:
                lines_to_display.add(close_line)
                continue

            # Also check if the opening line's containing node was executed
            # This handles: if (cond) { where cond spans multiple lines
            containing_node = self._find_containing_node(
                open_line, structural_info.node_spans
            )
            if containing_node:
                node_start, node_end, _ = containing_node
                if any(line in covered_set for line in range(node_start, node_end + 1)):
                    lines_to_display.add(close_line)

        # Step 3: Add comments near EXECUTED lines (not just displayed lines)
        # This prevents comments inside unexecuted blocks from being shown
        # just because there's a closing brace nearby
        for comment_line in structural_info.comment_lines:
            if self._should_display_comment(comment_line, covered_set):
                lines_to_display.add(comment_line)

        # Also add empty lines for readability (between nearby EXECUTED lines)
        for empty_line in structural_info.empty_lines:
            if self._should_display_empty_line(empty_line, covered_set):
                lines_to_display.add(empty_line)

        # Add multiline statement continuations
        for line in list(lines_to_display):
            containing_node = self._find_containing_node(
                line, structural_info.node_spans
            )
            if containing_node:
                node_start, node_end, node_type = containing_node
                # For non-compound nodes, add all lines in the node
                if node_type != "compound_statement":
                    for node_line in range(node_start, node_end + 1):
                        lines_to_display.add(node_line)

        return lines_to_display

    def _should_display_comment(
        self, comment_line: int, executed_lines: set[int]
    ) -> bool:
        """
        Decide if a comment should be displayed based on nearby EXECUTED lines.

        Important: We check against executed lines, not all displayed lines.
        This prevents comments inside unexecuted blocks from being shown
        just because there's a closing brace nearby.

        Args:
            comment_line: The comment line number
            executed_lines: Lines that were actually executed (from gcov)

        Returns:
            True if comment should be displayed
        """
        # Find nearest executed lines (not just displayed)
        prev_executed = None
        next_executed = None

        # Look backward (up to 5 lines)
        for check_line in range(comment_line - 1, max(0, comment_line - 6), -1):
            if check_line in executed_lines:
                prev_executed = check_line
                break

        # Look forward (up to 5 lines)
        for check_line in range(comment_line + 1, min(self.size + 1, comment_line + 6)):
            if check_line in executed_lines:
                next_executed = check_line
                break

        # Show comment if between executed code (within 5 lines on both sides)
        if prev_executed and next_executed:
            if (comment_line - prev_executed) <= 5 and (
                next_executed - comment_line
            ) <= 5:
                return True

        # Show comment immediately before executed code (<=2 lines away)
        if next_executed and (next_executed - comment_line) <= 2:
            return True

        return False

    def _should_display_empty_line(
        self, empty_line: int, executed_lines: set[int]
    ) -> bool:
        """
        Decide if an empty line should be displayed for readability.

        Important: We check against executed lines, not all displayed lines.
        This prevents empty lines inside unexecuted blocks from being shown.

        Args:
            empty_line: The empty line number
            executed_lines: Lines that were actually executed (from gcov)

        Returns:
            True if empty line should be displayed
        """
        # Check if there are executed lines very close on both sides (<=2 lines)
        prev_executed = None
        next_executed = None

        for check_line in range(empty_line - 1, max(0, empty_line - 3), -1):
            if check_line in executed_lines:
                prev_executed = check_line
                break

        for check_line in range(empty_line + 1, min(self.size + 1, empty_line + 3)):
            if check_line in executed_lines:
                next_executed = check_line
                break

        return prev_executed is not None and next_executed is not None

    def _generate_summary_with_folding(
        self, covered_set: set[int], lines_to_display: set[int], structural_info
    ) -> list[str]:
        """
        Generate summary list with unexecuted code folded.

        Args:
            covered_set: Set of executed lines
            lines_to_display: Set of lines to display
            structural_info: AST structural information

        Returns:
            List of summary lines
        """
        summary_list: list[str] = []
        i = self.begin_copyright_lines + 1

        while i <= self.size:
            if i in lines_to_display:
                # This line should be displayed
                summary_list.append(self.get_real_line_content(i))
                i += 1
            else:
                # Find the end of this unexecuted span
                span_start = i
                while i <= self.size and i not in lines_to_display:
                    i += 1
                span_end = i - 1

                # Create folded comment for this span
                comment = self._create_unexecuted_comment(
                    span_start, span_end, structural_info
                )
                if comment:
                    summary_list.append(comment)

        return summary_list

    def _merge_unexecuted_comments(self, summary_list):
        """Merge consecutive unexecuted code comments, directly extract information from the comment text"""
        # create a new list to store the merged results
        merged_list = []
        i = 0

        # compile the regex, for extracting line number and coverage information
        unexecuted_pattern = re.compile(
            rf"{self.comment_token} unexecuted: \((\d+)-(\d+)\), cov: (\d+)/(\d+) \(([0-9.]+)%\)"
        )

        while i < len(summary_list):
            line = summary_list[i]

            # check if the current line is an unexecuted code comment
            if unexecuted_pattern.search(line):
                # find consecutive unexecuted code comments
                consecutive_comments = [line]
                j = i + 1

                # Collect consecutive unexecuted comments, skipping intermediate non-code lines
                intermediate_lines = []

                while j < len(summary_list):
                    next_line = summary_list[j]

                    # Skip empty lines only
                    if not next_line.strip():
                        intermediate_lines.append(next_line)
                        j += 1
                        continue

                    # Check if it's another unexecuted comment
                    if unexecuted_pattern.search(next_line):
                        consecutive_comments.append(next_line)
                        intermediate_lines = []  # Reset, found another comment
                        j += 1
                        continue

                    # Any other content (including source comments) stops the merge
                    # This preserves source code comments that were intentionally displayed
                    break

                indent_match = re.match(r"^(\s*)", line)
                indent = indent_match.group(1) if indent_match else ""

                # if there are multiple consecutive comments, merge them
                if len(consecutive_comments) > 1:
                    # extract the information from the first comment
                    first_comment = consecutive_comments[0]
                    first_match = unexecuted_pattern.search(first_comment)

                    # extract the information from the last comment
                    last_comment = consecutive_comments[-1]
                    last_match = unexecuted_pattern.search(last_comment)

                    # if failed to extract information, keep the original
                    if not first_match or not last_match:
                        logger.warning(
                            "Failed to extract information from consecutive unexecuted comments"
                        )
                        for comment in consecutive_comments:
                            merged_list.append(comment)
                        i = j
                        continue

                    # get the start line number and end line number
                    start_line = int(first_match.group(1))
                    end_line = int(last_match.group(2))

                    # calculate the total coverage information
                    total_lines_with_coverage = 0
                    total_lines = 0

                    for comment in consecutive_comments:
                        match = unexecuted_pattern.search(comment)
                        if match:
                            total_lines_with_coverage += int(match.group(3))
                            total_lines += int(match.group(4))
                        else:
                            raise ValueError(
                                "Failed to extract information from consecutive unexecuted comments"
                            )

                    # calculate the total coverage ratio
                    overall_cov_ratio = (
                        total_lines_with_coverage / total_lines
                        if total_lines > 0
                        else 0
                    )

                    # create the merged comment
                    merged_comment = f"{indent}{self.comment_token} Unexecuted code (lines {start_line}-{end_line}) removed. Its line cov: {total_lines_with_coverage}/{total_lines} ({overall_cov_ratio:.0%})"
                    merged_list.append(merged_comment)

                    # update the index
                    i = j
                else:
                    # only one comment, add it directly but we need to change the format
                    match = unexecuted_pattern.search(line)
                    if match:
                        # percentage already has % symbol, no need to use .1% format
                        start_line = match.group(1)
                        end_line = match.group(2)
                        lines_with_cov = match.group(3)
                        total_lines = match.group(4)
                        cov_ratio = float(match.group(5)) / 100  # convert to 0-1 ratio
                        if start_line == end_line:
                            merged_comment = f"{indent}{self.comment_token} Unexecuted code (line {start_line}) removed. Its line cov: {lines_with_cov}/{total_lines} ({cov_ratio:.0%})"
                        else:
                            merged_comment = f"{indent}{self.comment_token} Unexecuted code (lines {start_line}-{end_line}) removed. Its line cov: {lines_with_cov}/{total_lines} ({cov_ratio:.0%})"
                    else:
                        raise ValueError(
                            "Failed to extract information from consecutive unexecuted comments"
                        )
                    merged_list.append(merged_comment)
                    i += 1
            else:
                # non-comment line, add it directly
                merged_list.append(line)
                i += 1

        return merged_list


def get_executed_blocks(trace_str: str) -> set[tuple[str, int]]:

    executed_blocks = set()
    executed_blocks.add(GLOBAL_BLOCK)

    for line in trace_str.split("\n"):
        match = re.match(TRACE_PATTERN, line.strip())
        if match:
            action, func_name, bb_id = match.groups()
            executed_blocks.add((func_name, int(bb_id)))

    return executed_blocks


def trace_compress(trace: str) -> list[tuple[str, str, list[int]]]:
    """
    Compress trace into call chain: [filename1][function_name1] -> [filename2][function_name2]

    Args:
        trace: original trace string

    Returns:
        compressed trace string
    """
    lines = trace.strip().split("\n")

    last_file_and_func = (None, None)
    cur_func_blocks = set()

    call_chain = []

    for line in lines:
        matches = re.findall(FILE_TRACE_PATTERN, line.strip())
        if len(matches) == 0:
            continue

        for match in matches:
            file_name, action, func_name, block_id = match
            block_id = int(block_id)
            if last_file_and_func == (None, None):
                last_file_and_func = (file_name, func_name)

            if (file_name, func_name) != last_file_and_func:
                call_chain.append(
                    (
                        last_file_and_func[0],
                        last_file_and_func[1],
                        list(cur_func_blocks),
                    )
                )
                last_file_and_func = (file_name, func_name)
                cur_func_blocks = set()

            if action == "enter":
                cur_func_blocks.add(block_id)

    # Add statistics for the last function
    if last_file_and_func != (None, None) and len(cur_func_blocks) > 0:
        call_chain.append(
            (last_file_and_func[0], last_file_and_func[1], list(cur_func_blocks))
        )

    return call_chain

"""
AST-based structural analyzer using tree-sitter.

This module extracts structural information from source code that gcov cannot provide,
such as brace matching, comment locations, and block boundaries.
"""

from dataclasses import dataclass

try:
    import tree_sitter_c
    import tree_sitter_cpp
    from tree_sitter import Language, Node, Parser

    TREE_SITTER_AVAILABLE = True
except ImportError:
    TREE_SITTER_AVAILABLE = False


@dataclass
class StructuralInfo:
    """
    Structural information extracted from AST that gcov cannot provide.
    Used to make display decisions for execution summary.
    """

    # For accurate coverage statistics (gcov may mark non-executable lines)
    executable_lines: set[int]
    # Lines that contain actual executable code (for counting)

    # AST node span information - the key to unified handling
    node_spans: dict[int, tuple[int, int, str]]
    # Maps: node_start_line -> (start_line, end_line, node_type)
    # If any line in a node is executed, all lines in the node should be displayed
    # This handles: multiline statements, block structures, etc.
    # Examples:
    #   if_statement at line 3-6: node_spans[3] = (3, 6, 'if_statement')
    #   function_call at line 10-12: node_spans[10] = (10, 12, 'expression_statement')

    # For display decisions on execution path
    comment_lines: set[int]
    # Lines with comments (full-line or inline on non-executable lines)
    # Used to: preserve comments between executed code

    empty_lines: set[int]
    # Lines that are empty or whitespace-only
    # Used to: preserve readability gaps between executed code

    closing_braces: dict[int, int]
    # Maps: } line_number -> matching { line_number
    # Used to: display } if corresponding { was executed
    # Note: With node_spans, this may become redundant

    # For block folding
    block_boundaries: dict[int, int]
    # Maps: block_start_line -> block_end_line
    # Used to: fold entire unexecuted blocks
    # Examples: if block, for block, function body


# Common executable node types (C and C++)
COMMON_EXECUTABLE_NODES = {
    "expression_statement",
    "return_statement",
    "if_statement",
    "for_statement",
    "while_statement",
    "do_statement",
    "switch_statement",
    "case_statement",
    "break_statement",
    "continue_statement",
    "goto_statement",
    "labeled_statement",
    "declaration",  # Function-local declarations
}

# C++ specific executable nodes
CPP_EXECUTABLE_NODES = {
    "try_statement",
    "throw_statement",
    "catch_clause",
    "new_expression",
    "delete_expression",
}

# Non-executable in global scope
GLOBAL_NON_EXECUTABLE = {
    "preproc_include",
    "preproc_def",
    "preproc_ifdef",
    "preproc_if",
    "preproc_elif",
    "preproc_else",
    "preproc_endif",
    "comment",
    "type_definition",  # typedef
    "struct_specifier",
    "enum_specifier",
    "union_specifier",
    "function_declaration",  # Declaration without body
}


def get_executable_node_types(language: str) -> set[str]:
    """Get executable node types based on language"""
    nodes = COMMON_EXECUTABLE_NODES.copy()
    if language in {"cpp", "c++", "cxx"}:
        nodes.update(CPP_EXECUTABLE_NODES)
    return nodes


class ASTAnalyzer:
    """Analyze source code structure using tree-sitter"""

    def __init__(self, source_code: str, language: str):
        """
        Initialize parser for C or C++.

        Args:
            source_code: Source code as string
            language: 'c' or 'cpp'

        Raises:
            ImportError: If tree-sitter is not available
            ValueError: If language is not supported
        """
        if not TREE_SITTER_AVAILABLE:
            raise ImportError(
                "tree-sitter is not available. Please install: "
                "pip install tree-sitter tree-sitter-c tree-sitter-cpp"
            )

        self.language = language.lower()
        self.parser = Parser()

        if self.language == "c":
            self.parser.language = Language(tree_sitter_c.language())
        elif self.language in {"cpp", "c++", "cxx"}:
            self.parser.language = Language(tree_sitter_cpp.language())
        else:
            raise ValueError(f"Unsupported language: {language}")

        self.source_code = source_code
        self.lines = source_code.split("\n")
        self.tree = self.parser.parse(bytes(source_code, "utf8"))
        self.executable_node_types = get_executable_node_types(self.language)

    def analyze(self) -> StructuralInfo:
        """
        Extract structural information from AST.

        Returns:
            StructuralInfo containing only essential information
        """
        executable_lines = self._extract_executable_lines()
        node_spans = self._extract_node_spans()
        comment_lines = self._extract_comment_lines()
        empty_lines = self._extract_empty_lines()
        closing_braces = self._match_closing_braces()
        block_boundaries = self._extract_block_boundaries()

        return StructuralInfo(
            executable_lines=executable_lines,
            node_spans=node_spans,
            comment_lines=comment_lines,
            empty_lines=empty_lines,
            closing_braces=closing_braces,
            block_boundaries=block_boundaries,
        )

    def _extract_executable_lines(self) -> set[int]:
        """
        Identify truly executable lines from AST.
        Similar to gcov but more accurate (no string/comment confusion).

        Returns:
            Set of line numbers (1-indexed) that contain executable code
        """
        executable_lines = set()

        # Preprocessor directives that may contain function definitions
        PREPROC_WITH_CODE = {
            "preproc_ifdef",
            "preproc_ifndef",
            "preproc_if",
            "preproc_elif",
            "preproc_else",
        }

        def traverse(node: Node, in_function: bool = False):
            """Recursively traverse AST to find executable nodes"""
            node_type = node.type

            # Skip comments
            if node_type == "comment":
                return

            # Handle preprocessor directives that may contain code
            # tree-sitter wraps #ifdef/#ifndef/#if content as children
            # We need to recursively process them to find function definitions
            if node_type in PREPROC_WITH_CODE:
                for child in node.children:
                    traverse(child, in_function=False)
                return

            # Function definition
            if node_type == "function_definition":
                # Mark function declaration lines as executable
                # For multi-line declarations like:
                #   int
                #   main(int argc, char **argv)
                #   {
                # We mark all lines from start to the opening brace
                start_line = node.start_point[0] + 1
                executable_lines.add(start_line)

                # Find compound_statement (function body) to get its start line
                for child in node.children:
                    if child.type == "compound_statement":
                        body_start = child.start_point[0] + 1
                        # Mark all lines from function start to body start
                        for ln in range(start_line, body_start + 1):
                            executable_lines.add(ln)
                        traverse(child, in_function=True)
                    else:
                        traverse(child, in_function=False)
                return

            # Handle standalone compound_statement in global scope
            # This occurs when macros like YY_DECL expand to function definitions
            # that tree-sitter cannot parse correctly (e.g., flex-generated code)
            if not in_function and node_type == "compound_statement":
                # Treat this as a function body - traverse with in_function=True
                traverse(node, in_function=True)
                return

            # In global scope, skip non-executable declarations
            if not in_function and node_type in GLOBAL_NON_EXECUTABLE:
                return

            # In function body, mark executable statements
            if in_function and node_type in self.executable_node_types:
                start_line = node.start_point[0] + 1
                executable_lines.add(start_line)

            # Recursively traverse children
            for child in node.children:
                traverse(child, in_function)

        traverse(self.tree.root_node)
        return executable_lines

    def _extract_comment_lines(self) -> set[int]:
        """
        Find lines with comments.
        Includes: full-line comments, inline comments on otherwise non-executable lines.
        Excludes: inline comments on executable code (e.g., "int x = 5; // init")

        Returns:
            Set of line numbers (1-indexed) with comments
        """
        comment_lines = set()

        def traverse(node: Node):
            """Recursively find comment nodes"""
            if node.type == "comment":
                # Get all lines spanned by this comment
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                for line_num in range(start_line, end_line + 1):
                    comment_lines.add(line_num)

            for child in node.children:
                traverse(child)

        traverse(self.tree.root_node)

        # Filter out comments on executable lines
        # (those will be displayed anyway if the line is executed)
        executable_lines = self._extract_executable_lines()

        # Only keep comments that are NOT on the same line as executable code
        filtered_comments = set()
        for line_num in comment_lines:
            line_content = (
                self.lines[line_num - 1] if line_num <= len(self.lines) else ""
            )
            # Check if there's executable code on this line
            if line_num not in executable_lines:
                filtered_comments.add(line_num)
            else:
                # Check if the line is ONLY a comment (e.g., line starts with //)
                stripped = line_content.strip()
                if stripped.startswith("//") or stripped.startswith("/*"):
                    filtered_comments.add(line_num)

        return filtered_comments

    def _extract_empty_lines(self) -> set[int]:
        """
        Find empty or whitespace-only lines.

        Returns:
            Set of line numbers (1-indexed) that are empty
        """
        return {i + 1 for i, line in enumerate(self.lines) if not line.strip()}

    def _match_closing_braces(self) -> dict[int, int]:
        """
        Match closing braces to opening braces.

        Returns:
            Dict mapping } line_number -> { line_number
        """
        brace_matches = {}
        brace_stack = []  # Stack of (line_num, char_pos) for opening braces

        for line_num, line in enumerate(self.lines, start=1):
            for char_pos, char in enumerate(line):
                if char == "{":
                    brace_stack.append((line_num, char_pos))
                elif char == "}":
                    if brace_stack:
                        open_line, _ = brace_stack.pop()
                        brace_matches[line_num] = open_line

        return brace_matches

    def _extract_node_spans(self) -> dict[int, tuple[int, int, str]]:
        """
        Extract AST node spans for unified display logic.

        Returns:
            Dict mapping node_start_line -> (start_line, end_line, node_type)

        Key strategy: Extract fine-grained nodes, especially separating
        conditions from bodies for control flow statements.

        For example, for "if (cond) { body }":
        - Extract condition part separately
        - Extract body part separately
        - This allows displaying condition without body
        """
        node_spans = {}

        # Simple statement types (no body, treat as complete unit)
        SIMPLE_STATEMENT_TYPES = {
            "expression_statement",
            "declaration",
            "return_statement",
            "break_statement",
            "continue_statement",
            "goto_statement",
            "case_statement",
        }

        def traverse(node: Node):
            """Recursively extract node spans with fine-grained handling"""

            # For control flow statements, extract condition separately from body
            if node.type in {
                "if_statement",
                "for_statement",
                "while_statement",
                "switch_statement",
            }:
                # Find condition and body children
                condition_node = None
                body_node = None

                for child in node.children:
                    if child.type in {"parenthesized_expression", "condition_clause"}:
                        condition_node = child
                    elif child.type == "compound_statement":
                        body_node = child

                # Extract condition as a separate span (multiline conditions)
                if condition_node:
                    cond_start = condition_node.start_point[0] + 1
                    cond_end = condition_node.end_point[0] + 1
                    node_spans[cond_start] = (
                        cond_start,
                        cond_end,
                        f"{node.type}_condition",
                    )
                else:
                    # No explicit condition node, use statement start to opening brace
                    stmt_start = node.start_point[0] + 1
                    if body_node:
                        body_start = body_node.start_point[0] + 1
                        # Condition spans from statement start to before body
                        node_spans[stmt_start] = (
                            stmt_start,
                            body_start,
                            f"{node.type}_condition",
                        )
                    else:
                        # No body, treat entire statement as condition
                        stmt_end = node.end_point[0] + 1
                        node_spans[stmt_start] = (stmt_start, stmt_end, node.type)

                # Recursively process body (will be extracted as compound_statement)
                if body_node:
                    traverse(body_node)

                # Process other children (e.g., else clause)
                for child in node.children:
                    if child != condition_node and child != body_node:
                        traverse(child)

                return

            # For function definitions, similar strategy
            if node.type == "function_definition":
                # Extract function signature (before body)
                func_start = node.start_point[0] + 1

                # Find the compound_statement (body)
                body_node = None
                for child in node.children:
                    if child.type == "compound_statement":
                        body_node = child
                        break

                if body_node:
                    body_start = body_node.start_point[0] + 1
                    # Function signature
                    node_spans[func_start] = (
                        func_start,
                        body_start - 1,
                        "function_signature",
                    )
                    # Process body separately
                    traverse(body_node)
                else:
                    # No body (declaration only)
                    func_end = node.end_point[0] + 1
                    node_spans[func_start] = (func_start, func_end, node.type)

                return

            # Simple statements and compound statements - treat as complete units
            if node.type in SIMPLE_STATEMENT_TYPES or node.type == "compound_statement":
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                node_spans[start_line] = (start_line, end_line, node.type)

            # Recursively process children
            for child in node.children:
                traverse(child)

        traverse(self.tree.root_node)
        return node_spans

    def _extract_block_boundaries(self) -> dict[int, int]:
        """
        Extract code block boundaries from AST.

        Returns:
            Dict mapping block_start_line -> block_end_line
            Includes: if blocks, for blocks, while blocks, function bodies
        """
        block_boundaries = {}

        # Node types that define blocks
        BLOCK_NODE_TYPES = {
            "compound_statement",  # { }
            "if_statement",
            "for_statement",
            "while_statement",
            "do_statement",
            "switch_statement",
            "function_definition",
        }

        def traverse(node: Node):
            """Recursively find block structures"""
            if node.type in BLOCK_NODE_TYPES:
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                block_boundaries[start_line] = end_line

            for child in node.children:
                traverse(child)

        traverse(self.tree.root_node)
        return block_boundaries

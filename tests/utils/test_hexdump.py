"""
Tests for hexdump formatting functions.

Strictly compares our implementation with system xxd output to ensure consistency.
"""

import os
import subprocess

import pytest

from app.agents.tools.seed_query import _format_hexdump
from app.utils.utils import _bytes_to_ascii, _bytes_to_hexdump


def run_xxd(data: bytes) -> str:
    """Run system xxd command and return output."""
    result = subprocess.run(
        ["xxd"],
        input=data,
        capture_output=True,
        check=True,
    )
    return result.stdout.decode("utf-8")


def parse_xxd_output(xxd_output: str) -> list[tuple[str, str]]:
    """
    Parse xxd output into list of (hex_part, ascii_part) tuples.

    xxd format: "00000000: 774f 4632 0001 0000 0000 0248 000d 0000  wOF2.......H...."
    """
    result = []
    for line in xxd_output.strip().split("\n"):
        if not line or ":" not in line:
            continue
        # Remove address prefix "00000000: "
        after_addr = line.split(":", 1)[1]
        # Split by double space to separate hex and ASCII
        parts = after_addr.rsplit("  ", 1)
        hex_part = parts[0].strip()
        ascii_part = parts[1] if len(parts) > 1 else ""
        result.append((hex_part, ascii_part))
    return result


def parse_our_output(our_output: str) -> list[tuple[str, str]]:
    """
    Parse our _format_hexdump output into list of (hex_part, ascii_part) tuples.

    Our format: "774f 4632 0001 0000 0000 0248 000d 0000 | wOF2.......H...."
    """
    result = []
    for line in our_output.strip().split("\n"):
        if not line or "|" not in line:
            continue
        parts = line.split("|", 1)
        hex_part = parts[0].strip()
        ascii_part = parts[1].strip() if len(parts) > 1 else ""
        result.append((hex_part, ascii_part))
    return result


class TestBytesToAscii:
    """Tests for _bytes_to_ascii function."""

    def test_printable_ascii(self):
        """Printable ASCII characters should be preserved."""
        data = b"Hello, World!"
        assert _bytes_to_ascii(data) == "Hello, World!"

    def test_non_printable_replaced_with_dot(self):
        """Non-printable characters should be replaced with '.'"""
        data = b"\x00\x01\x02\x03"
        assert _bytes_to_ascii(data) == "...."

    def test_mixed_content(self):
        """Mixed printable and non-printable characters."""
        data = b"wOF2\x00\x01\x00\x00"
        assert _bytes_to_ascii(data) == "wOF2...."

    def test_boundary_characters(self):
        """Test boundary characters (space=32, DEL=127)."""
        # Space (32) should be preserved
        assert _bytes_to_ascii(b" ") == " "
        # Character 31 should be replaced
        assert _bytes_to_ascii(b"\x1f") == "."
        # Character 126 (~) should be preserved
        assert _bytes_to_ascii(b"~") == "~"
        # Character 127 (DEL) should be replaced
        assert _bytes_to_ascii(b"\x7f") == "."

    def test_empty_data(self):
        """Empty data should return empty string."""
        assert _bytes_to_ascii(b"") == ""

    @pytest.mark.parametrize("byte_val", range(256))
    def test_all_byte_values(self, byte_val):
        """Test all 256 possible byte values."""
        data = bytes([byte_val])
        result = _bytes_to_ascii(data)
        if 32 <= byte_val < 127:
            assert result == chr(
                byte_val
            ), f"Byte {byte_val} should be '{chr(byte_val)}'"
        else:
            assert result == ".", f"Byte {byte_val} should be '.'"


class TestBytesToHexdump:
    """Tests for _bytes_to_hexdump function (used for code generation)."""

    def test_basic_format(self):
        """Test basic hexdump format for code generation."""
        data = b"wOF2"
        result = _bytes_to_hexdump(data)
        # Should have format: '        "774f 4632",  # wOF2'
        assert '"774f 4632"' in result
        assert "# wOF2" in result

    def test_16_bytes_single_line(self):
        """16 bytes should produce exactly one line."""
        data = bytes.fromhex("774f46320001000000000248000d0000")
        result = _bytes_to_hexdump(data)
        lines = result.strip().split("\n")
        assert len(lines) == 1

    def test_multi_line(self):
        """More than 16 bytes should produce multiple lines."""
        data = b"A" * 32
        result = _bytes_to_hexdump(data)
        lines = result.strip().split("\n")
        assert len(lines) == 2


class TestFormatHexdump:
    """Tests for _format_hexdump function (used for display)."""

    def test_basic_format(self):
        """Test basic hexdump format for display."""
        data = b"wOF2"
        result = _format_hexdump(data)
        assert "774f 4632" in result
        assert "| wOF2" in result

    def test_16_bytes_alignment(self):
        """16 bytes should be properly aligned."""
        data = bytes.fromhex("774f46320001000000000248000d0000")
        result = _format_hexdump(data)
        assert "774f 4632 0001 0000 0000 0248 000d 0000" in result
        assert "wOF2.......H...." in result

    def test_less_than_16_bytes_padded(self):
        """Less than 16 bytes should have padded hex part for alignment."""
        data = b"wOF2"
        result = _format_hexdump(data)
        lines = result.split("\n")
        parts = lines[0].split("|")
        # Hex part should be padded to 39 chars + 1 space before |
        assert len(parts[0]) == 40

    def test_multi_line(self):
        """More than 16 bytes should produce multiple lines."""
        data = b"A" * 32
        result = _format_hexdump(data)
        lines = result.strip().split("\n")
        assert len(lines) == 2

    def test_empty_data(self):
        """Empty data should return empty string."""
        result = _format_hexdump(b"")
        assert result == ""


class TestStrictXxdComparison:
    """
    Strict tests comparing our output with system xxd command.

    Our format differs from xxd in:
    - No address prefix (xxd has "00000000: ")
    - Different separator (" | " vs "  ")

    But hex bytes grouping and ASCII representation MUST be identical.
    """

    # Test data: various binary patterns
    TEST_DATA = [
        # (name, data)
        ("woff2_header", bytes.fromhex("774f46320001000000000248000d0000")),
        ("png_header", bytes.fromhex("89504e470d0a1a0a0000000d49484452")),
        ("all_zeros", b"\x00" * 16),
        ("all_ff", b"\xff" * 16),
        ("printable_ascii", b"Hello, World!!!"),
        ("mixed_binary", b"wOF2\x00\x01\x00\x00\xff\xfe\xfd\xfc\x80\x81\x82\x83"),
        ("partial_line_4bytes", b"wOF2"),
        ("partial_line_8bytes", b"wOF2\x00\x01\x00\x00"),
        ("partial_line_15bytes", b"A" * 15),
        ("exactly_16_bytes", b"B" * 16),
        ("exactly_32_bytes", b"C" * 32),
        ("17_bytes", b"D" * 17),
        ("special_chars", b"\x00\x01\x02\x1f\x20\x7e\x7f\x80\xff"),
    ]

    @pytest.mark.parametrize("name,data", TEST_DATA)
    def test_hex_part_matches_xxd(self, name, data):
        """Verify hex byte grouping matches xxd exactly."""
        xxd_output = run_xxd(data)
        xxd_parsed = parse_xxd_output(xxd_output)

        our_output = _format_hexdump(data)
        our_parsed = parse_our_output(our_output)

        # Compare number of lines
        assert len(xxd_parsed) == len(
            our_parsed
        ), f"[{name}] Line count mismatch: xxd={len(xxd_parsed)}, ours={len(our_parsed)}"

        # Compare each line's hex part
        for i, ((xxd_hex, _), (our_hex, _)) in enumerate(zip(xxd_parsed, our_parsed)):
            assert (
                xxd_hex == our_hex
            ), f"[{name}] Line {i} hex mismatch:\n  xxd:  '{xxd_hex}'\n  ours: '{our_hex}'"

    @pytest.mark.parametrize("name,data", TEST_DATA)
    def test_ascii_part_matches_xxd(self, name, data):
        """Verify ASCII representation matches xxd exactly."""
        xxd_output = run_xxd(data)
        xxd_parsed = parse_xxd_output(xxd_output)

        our_output = _format_hexdump(data)
        our_parsed = parse_our_output(our_output)

        # Compare each line's ASCII part
        for i, ((_, xxd_ascii), (_, our_ascii)) in enumerate(
            zip(xxd_parsed, our_parsed)
        ):
            assert (
                xxd_ascii == our_ascii
            ), f"[{name}] Line {i} ASCII mismatch:\n  xxd:  '{xxd_ascii}'\n  ours: '{our_ascii}'"

    def test_random_binary_data(self):
        """Test with random binary data."""
        # Generate deterministic "random" data for reproducibility
        import random

        random.seed(42)
        data = bytes(random.randint(0, 255) for _ in range(100))

        xxd_output = run_xxd(data)
        xxd_parsed = parse_xxd_output(xxd_output)

        our_output = _format_hexdump(data)
        our_parsed = parse_our_output(our_output)

        for i, ((xxd_hex, xxd_ascii), (our_hex, our_ascii)) in enumerate(
            zip(xxd_parsed, our_parsed)
        ):
            assert xxd_hex == our_hex, f"Line {i} hex mismatch"
            assert xxd_ascii == our_ascii, f"Line {i} ASCII mismatch"

    def test_real_woff2_file_header(self):
        """Test with actual woff2 file header bytes."""
        # First 64 bytes of a typical woff2 file
        data = bytes.fromhex(
            "774f46320001000000000248000d0000"
            "000005f0000001f60001000000000000"
            "00000000000000000000000000000000"
            "3f4646544d1c0656008242080411080a"
        )

        xxd_output = run_xxd(data)
        xxd_parsed = parse_xxd_output(xxd_output)

        our_output = _format_hexdump(data)
        our_parsed = parse_our_output(our_output)

        assert len(xxd_parsed) == len(our_parsed)
        for i, ((xxd_hex, xxd_ascii), (our_hex, our_ascii)) in enumerate(
            zip(xxd_parsed, our_parsed)
        ):
            assert xxd_hex == our_hex, f"Line {i} hex mismatch"
            assert xxd_ascii == our_ascii, f"Line {i} ASCII mismatch"


class TestHexdumpRoundTrip:
    """Tests to verify hexdump output can be converted back to original bytes."""

    @pytest.mark.parametrize("size", [1, 4, 15, 16, 17, 32, 100, 256])
    def test_code_generation_roundtrip_various_sizes(self, size):
        """Verify _bytes_to_hexdump generates code that reproduces original data."""
        import binascii
        import random

        random.seed(size)  # Deterministic for reproducibility
        original = bytes(random.randint(0, 255) for _ in range(size))

        # Generate code
        hexdump_code = _bytes_to_hexdump(original)

        # Extract hex strings from generated code
        hex_data = []
        for line in hexdump_code.split("\n"):
            if '"' in line:
                hex_str = line.split('"')[1]
                hex_data.append(hex_str)

        # Convert back to bytes (same logic as generated code)
        hex_str = "".join(line.replace(" ", "") for line in hex_data)
        regenerated = binascii.unhexlify(hex_str)

        assert original == regenerated, f"Roundtrip failed for size {size}"

    def test_code_generation_produces_valid_python(self):
        """Verify generated code is valid Python that can be executed."""
        from app.utils.utils import get_generator_from_seed

        original = bytes.fromhex("774f46320001000000000248000d0000")

        # Generate the full seed generator code
        code = get_generator_from_seed(original)

        # Execute the generated code
        exec_globals = {}
        exec(code, exec_globals)

        # Call the generated function
        exec_globals["generate_seed_file"]()

        # Verify the generated file
        with open("seed", "rb") as f:
            regenerated = f.read()

        os.remove("seed")

        assert original == regenerated


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_single_byte(self):
        """Test single byte input."""
        for byte_val in [0x00, 0x41, 0x7F, 0x80, 0xFF]:
            data = bytes([byte_val])
            xxd_output = run_xxd(data)
            xxd_parsed = parse_xxd_output(xxd_output)

            our_output = _format_hexdump(data)
            our_parsed = parse_our_output(our_output)

            assert len(xxd_parsed) == len(our_parsed) == 1
            assert (
                xxd_parsed[0][0] == our_parsed[0][0]
            ), f"Hex mismatch for byte {byte_val:#04x}"
            assert (
                xxd_parsed[0][1] == our_parsed[0][1]
            ), f"ASCII mismatch for byte {byte_val:#04x}"

    def test_odd_number_of_bytes(self):
        """Test odd number of bytes (1, 3, 5, 7, ...)."""
        for size in [1, 3, 5, 7, 9, 11, 13, 15, 17, 31]:
            data = bytes(range(size))
            xxd_output = run_xxd(data)
            xxd_parsed = parse_xxd_output(xxd_output)

            our_output = _format_hexdump(data)
            our_parsed = parse_our_output(our_output)

            for i, ((xxd_hex, xxd_ascii), (our_hex, our_ascii)) in enumerate(
                zip(xxd_parsed, our_parsed)
            ):
                assert xxd_hex == our_hex, f"Size {size}, line {i}: hex mismatch"
                assert xxd_ascii == our_ascii, f"Size {size}, line {i}: ASCII mismatch"

    def test_all_256_byte_values_in_sequence(self):
        """Test all 256 byte values in sequence."""
        data = bytes(range(256))
        xxd_output = run_xxd(data)
        xxd_parsed = parse_xxd_output(xxd_output)

        our_output = _format_hexdump(data)
        our_parsed = parse_our_output(our_output)

        assert len(xxd_parsed) == len(our_parsed) == 16  # 256 / 16 = 16 lines

        for i, ((xxd_hex, xxd_ascii), (our_hex, our_ascii)) in enumerate(
            zip(xxd_parsed, our_parsed)
        ):
            assert xxd_hex == our_hex, f"Line {i}: hex mismatch"
            assert xxd_ascii == our_ascii, f"Line {i}: ASCII mismatch"

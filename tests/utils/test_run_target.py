import os
import signal

import pytest

from app.utils.utils import STDERR_TRUNCATE_LENGTH, run_target


def test_normal_execution():
    """Test normal execution without any crashes or errors."""
    command = """echo $(cat seed)"""
    generator = f"""def generate_seed_file():
    file = open("seed", "w")
    file.write("{repr("Hello, World!")}")
    file.close()"""
    result = run_target(command, generator, timeout=1, save_seed_file=False)
    assert result["exec_success"] is True
    assert result["target_crashed"] is False
    assert result["target_return_code"] == 0
    assert result["exec_error"] is None
    assert result["target_timeout"] is False


def test_syntax_error():
    """Test execution with syntax error."""
    command = """echo $(cat seed)"""
    generator = """
def generate_seed_file():
    file = open("seed", "w")
    file.write("\"Hello, World!") # missing closing parenthesis
    file.close()
"""
    result = run_target(command, generator, timeout=1, save_seed_file=False)
    assert result["exec_success"] is False
    assert result["target_crashed"] is False
    assert result["target_return_code"] is None
    assert "unterminated string literal" in result["exec_error"]
    assert result["target_timeout"] is False


def test_non_zero_exit_code():
    """Test execution with non-zero exit code but no crash."""
    command = """python3 -c \"$(cat seed)\""""
    generator = """
def generate_seed_file():
    file = open("seed", "w")
    file.write("import sys; sys.exit(1)")
    file.close()
"""
    result = run_target(command, generator, timeout=1, save_seed_file=False)
    print(result)
    assert result["exec_success"] is True
    assert result["target_crashed"] is False
    assert result["target_return_code"] == 1
    assert result["exec_error"] is None
    assert result["target_stderr"] == ""
    assert result["target_timeout"] is False


def test_segmentation_fault():
    """Test execution with segmentation fault."""
    command = """python3 seed"""
    generator = """
def generate_seed_file():
    file = open("seed", "w")
    file.write("import ctypes; ctypes.string_at(0xdeadbeef)")
    file.close()
"""
    result = run_target(command, generator, timeout=3, save_seed_file=False)
    assert result["exec_success"] is True
    assert result["target_crashed"] is True
    # With shell (default): 128 + signal_number (139 for SIGSEGV)
    # No shell: -signal_number (-11 for SIGSEGV)
    assert result["target_return_code"] == 128 + signal.SIGSEGV
    assert "SIGSEGV" in result["target_crash_reason"]
    assert result["target_timeout"] is False


@pytest.mark.skipif(
    not os.path.exists("/usr/bin/gcc"), reason="No C compiler available"
)
def test_asan_crash():
    """Test detection of ASAN crashes if C compiler is available."""
    # This test doesn't fit the seed file pattern, so we use a generator that creates
    # a script that compiles and runs the C program
    command = "bash seed"
    generator = """
def generate_seed_file():
    import tempfile
    c_code = '''#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main() {
    fprintf(stderr, "Hello, World!");
    sleep(2);
    // Use heap allocation so ASAN detects the error
    int *a = malloc(10 * sizeof(int));
    int b = a[10];  // Heap buffer overflow - ASAN detects this
    free(a);
    return 0;
}'''
    
    # Write C code to file
    with open("test_asan.c", "w") as f:
        f.write(c_code)
    
    # Create a bash script that compiles with both ASAN and UBSAN and runs
    script = '''#!/bin/bash
gcc -fsanitize=address,undefined -o test_asan test_asan.c
./test_asan
'''
    with open("seed", "w") as f:
        f.write(script)
    import os
    os.chmod("seed", 0o755)
"""

    # List of files to cleanup
    cleanup_files = ["test_asan", "test_asan.c"]

    try:
        result = run_target(command, generator, timeout=10, save_seed_file=False)
        assert result["exec_success"] is True
        assert result["target_crashed"] is True
        assert result["target_return_code"] == 128 + signal.SIGABRT
        assert (
            "Hello, World!" in result["target_stderr"]
        )  # ensure the stderr before crash is kept
        assert "AddressSanitizer" in result["target_stderr"]
        assert result["target_timeout"] is False

        result = run_target(command, generator, timeout=1, save_seed_file=False)
        assert result["exec_success"] is True
        assert result["target_crashed"] is False
        assert "Hello, World!" in result["target_stderr"]
        assert result["target_return_code"] in [-signal.SIGKILL, 128 + signal.SIGKILL]
        assert result["target_timeout"] is True
    finally:
        # Cleanup - always executed even if test fails
        for filename in cleanup_files:
            if os.path.exists(filename):
                os.remove(filename)


def test_invalid_command():
    """Test execution with invalid command."""
    command = "non_existent_command"
    generator = """
def generate_seed_file():
    # Empty seed file for this test
    with open("seed", "w") as f:
        f.write("")
"""
    result = run_target(command, generator, timeout=1, save_seed_file=False)
    assert result["exec_success"] is True
    assert result["target_crashed"] is False
    assert result["target_return_code"] == 127  # Command not found
    assert (
        "not found" in result["target_stderr"]
        or "No such file or directory" in result["target_stderr"]
    )
    assert result["target_timeout"] is False


def test_timeout():
    """Test execution with timeout."""
    command = "python3 seed"
    generator = """
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("import time; time.sleep(5)")
"""
    result = run_target(
        command, generator, timeout=1, save_seed_file=False
    )  # Set timeout to 1 second. The target program will sleep for 5 seconds
    assert result["exec_success"] is True
    assert result["target_crashed"] is False
    # With timeout, return code should be SIGKILL (128 + 9 or -9)
    assert result["target_return_code"] in [-signal.SIGKILL, 128 + signal.SIGKILL]
    assert result["target_timeout"] is True
    assert result["exec_error"] is None


def test_normal_execution_without_timeout():
    """Test normal execution without timeout."""
    command = "python3 seed"
    generator = """
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("import time; import sys; time.sleep(1); sys.exit(0)")
"""
    result = run_target(command, generator, timeout=2, save_seed_file=False)
    assert result["exec_success"] is True
    assert result["target_crashed"] is False
    assert result["target_return_code"] == 0
    assert result["target_timeout"] is False
    assert result["exec_error"] is None


def test_parallel_execution_with_timeout():
    """Test parallel execution with different timeouts."""
    import concurrent.futures

    def create_test_case(sleep_time: int):
        command = "python3 seed"
        generator = f"""
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("import time; time.sleep({sleep_time})")
"""
        return command, generator

    # Create test cases with different sleep times
    test_cases = [
        (create_test_case(1), 2),  # Should complete
        (create_test_case(3), 1),  # Should timeout
        (create_test_case(2), 3),  # Should complete
    ]

    # Run tests in parallel
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [
            executor.submit(
                run_target, command, generator, timeout=timeout, save_seed_file=False
            )
            for (command, generator), timeout in test_cases
        ]
        results = [future.result() for future in futures]

    # Verify results
    assert results[0]["exec_success"] is True
    assert results[0]["target_timeout"] is False
    assert results[0]["target_return_code"] == 0

    assert results[1]["exec_success"] is True
    assert results[1]["target_timeout"] is True
    assert results[1]["target_return_code"] in [-signal.SIGKILL, 128 + signal.SIGKILL]
    assert results[1]["target_stderr"] == ""

    assert results[2]["exec_success"] is True
    assert results[2]["target_timeout"] is False
    assert results[2]["target_return_code"] == 0


def test_parallel_execution_with_crash():
    """Test parallel execution with crash and timeout."""
    import concurrent.futures

    # Create test cases
    crash_command = "python3 seed"
    crash_generator = """
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("import ctypes; ctypes.string_at(0xdeadbeef)")
"""

    timeout_command = "python3 seed"
    timeout_generator = """
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("import time; time.sleep(3)")
"""

    # Run tests in parallel
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(
                run_target,
                crash_command,
                crash_generator,
                timeout=5,
                save_seed_file=False,
            ),
            executor.submit(
                run_target,
                timeout_command,
                timeout_generator,
                timeout=1,
                save_seed_file=False,
            ),
        ]
        results = [future.result() for future in futures]

    # Verify crash result
    assert results[0]["exec_success"] is True
    assert results[0]["target_timeout"] is False
    assert results[0]["target_crashed"] is True
    assert "SIGSEGV" in results[0]["target_crash_reason"]

    # Verify timeout result
    assert results[1]["exec_success"] is True
    assert results[1]["target_timeout"] is True
    assert results[1]["target_crashed"] is False
    assert results[1]["target_return_code"] in [-signal.SIGKILL, 128 + signal.SIGKILL]


def test_parallel_execution_with_syntax_error():
    """Test parallel execution with syntax error and normal execution."""
    import concurrent.futures

    # Create test cases
    syntax_error_command = "python3 seed"
    syntax_error_generator = """
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("print('Hello')"  # Missing closing parenthesis
"""

    normal_command = "echo Hello, World!"
    normal_generator = """
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("")
"""

    # Run tests in parallel
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(
                run_target,
                syntax_error_command,
                syntax_error_generator,
                timeout=5,
                save_seed_file=False,
            ),
            executor.submit(
                run_target,
                normal_command,
                normal_generator,
                timeout=5,
                save_seed_file=False,
            ),
        ]
        results = [future.result() for future in futures]

    # Verify syntax error result
    assert results[0]["exec_success"] is False
    assert results[0]["target_timeout"] is False
    assert "never closed" in results[0]["exec_error"]

    # Verify normal execution result
    assert results[1]["exec_success"] is True
    assert results[1]["target_timeout"] is False
    assert results[1]["target_return_code"] == 0


def test_stderr_truncation():
    """Test that when stderr exceeds STDERR_TRUNCATE_LENGTH, it is truncated and a truncation message is added."""
    command = "python3 seed"
    generator = f"""
def generate_seed_file():
    with open("seed", "w") as f:
        # Generate Python code that writes a large stderr output
        size = {STDERR_TRUNCATE_LENGTH + 100000}
        f.write(f"import sys; s = 'x' * {{size}}; sys.stderr.write(s)")
"""
    result = run_target(command, generator, timeout=5, save_seed_file=False)

    assert result["exec_success"] is True
    assert result["target_crashed"] is False
    assert result["target_return_code"] == 0
    assert result["exec_error"] is None
    assert result["target_timeout"] is False

    # verify the stderr is truncated to STDERR_TRUNCATE_LENGTH
    assert (
        result["target_stderr"]
        == "x" * (STDERR_TRUNCATE_LENGTH) + "... and more (truncated)"
    )


@pytest.mark.skipif(
    not os.path.exists("/usr/bin/gcc"), reason="No C compiler available"
)
def test_ubsan_only_shift_overflow():
    """Test detection of UBSAN errors (shift overflow) with both ASAN and UBSAN enabled."""
    # Test case: left shift overflow - shifting beyond bit width causes UB
    # Note: Both ASAN and UBSAN are enabled to match real-world usage
    command = "bash seed"
    generator = """
def generate_seed_file():
    import tempfile
    c_code = '''#include <stdio.h>
#include <stdlib.h>

int main() {
    // Shift overflow: shifting a 1 by 70 bits in a 32/64-bit int
    // This triggers UBSAN but not ASAN (no memory error)
    int x = 1;
    long long y = x << 70;  // UB: shift amount >= width of type
    printf("Result: %lld\\\\n", y);
    return 0;
}'''
    
    # Write C code to file
    with open("test_ubsan_shift.c", "w") as f:
        f.write(c_code)
    
    # Create a bash script that compiles with both ASAN and UBSAN and runs
    script = '''#!/bin/bash
gcc -fsanitize=address,undefined -fno-sanitize-recover=all -o test_ubsan_shift test_ubsan_shift.c
./test_ubsan_shift
'''
    with open("seed", "w") as f:
        f.write(script)
    import os
    os.chmod("seed", 0o755)
"""

    # List of files to cleanup
    cleanup_files = ["test_ubsan_shift", "test_ubsan_shift.c"]

    try:
        result = run_target(command, generator, timeout=5, save_seed_file=False)

        assert result["exec_success"] is True
        assert result["target_crashed"] is True
        # UBSAN with abort_on_error=1 should cause SIGABRT
        assert result["target_return_code"] in [-signal.SIGABRT, 128 + signal.SIGABRT]
        # Should contain UBSAN error message about shift
        assert "runtime error" in result["target_stderr"]
        assert "shift" in result["target_stderr"].lower()
        # In this case, UBSAN detects the error first (at compile/runtime boundary)
        # so we may not see detailed AddressSanitizer output due to halt_on_error
        assert result["target_timeout"] is False
    finally:
        # Cleanup - always executed even if test fails
        for filename in cleanup_files:
            if os.path.exists(filename):
                os.remove(filename)


@pytest.mark.skipif(
    not os.path.exists("/usr/bin/gcc"), reason="No C compiler available"
)
def test_ubsan_only_integer_overflow():
    """Test detection of UBSAN errors (signed integer overflow) with both ASAN and UBSAN enabled."""
    # Test case: signed integer overflow
    # Note: Both ASAN and UBSAN are enabled to match real-world usage
    command = "bash seed"
    generator = """
def generate_seed_file():
    c_code = '''#include <stdio.h>
#include <limits.h>

int main() {
    // Signed integer overflow: INT_MAX + 1
    // This triggers UBSAN but not ASAN
    int x = INT_MAX;
    int y = x + 1;  // UB: signed overflow
    printf("Result: %d\\\\n", y);
    return 0;
}'''
    
    with open("test_ubsan_overflow.c", "w") as f:
        f.write(c_code)
    
    script = '''#!/bin/bash
gcc -fsanitize=address,undefined -fno-sanitize-recover=all -o test_ubsan_overflow test_ubsan_overflow.c
./test_ubsan_overflow
'''
    with open("seed", "w") as f:
        f.write(script)
    import os
    os.chmod("seed", 0o755)
"""

    # List of files to cleanup
    cleanup_files = ["test_ubsan_overflow", "test_ubsan_overflow.c"]

    try:
        result = run_target(command, generator, timeout=5, save_seed_file=False)

        assert result["exec_success"] is True
        assert result["target_crashed"] is True
        assert result["target_return_code"] in [-signal.SIGABRT, 128 + signal.SIGABRT]
        assert "runtime error" in result["target_stderr"]
        assert (
            "overflow" in result["target_stderr"].lower()
            or "signed integer" in result["target_stderr"]
        )
        # UBSAN detects this error first, so we get UBSAN output
        assert result["target_timeout"] is False
    finally:
        # Cleanup - always executed even if test fails
        for filename in cleanup_files:
            if os.path.exists(filename):
                os.remove(filename)


@pytest.mark.skipif(
    not os.path.exists("/usr/bin/gcc"), reason="No C compiler available"
)
def test_ubsan_vs_asan_output_difference():
    """Test the difference in stderr output when UBSAN vs ASAN detects the error first."""
    # This test demonstrates the issue we discovered: when both ASAN and UBSAN are enabled,
    # UBSAN halt_on_error causes shorter stderr output for UB errors,
    # while ASAN produces detailed reports for memory errors

    # List of files to cleanup
    cleanup_files = [
        "test_ubsan_bounds",
        "test_ubsan_bounds.c",
        "test_asan_heap",
        "test_asan_heap.c",
    ]

    try:
        # Test 1: UBSAN detects error first (should have shorter output due to halt_on_error)
        command1 = "bash seed"
        generator1 = """
def generate_seed_file():
    c_code = '''#include <stdio.h>

int main() {
    int arr[4];
    // This triggers UBSAN first (compile-time known array bounds)
    // Even though ASAN is also enabled, UBSAN catches it first
    int x = arr[10];
    return 0;
}'''
    
    with open("test_ubsan_bounds.c", "w") as f:
        f.write(c_code)
    
    script = '''#!/bin/bash
gcc -fsanitize=address,undefined -fno-sanitize-recover=all -o test_ubsan_bounds test_ubsan_bounds.c
./test_ubsan_bounds
'''
    with open("seed", "w") as f:
        f.write(script)
    import os
    os.chmod("seed", 0o755)
"""
        result1 = run_target(command1, generator1, timeout=5, save_seed_file=False)

        # Test 2: ASAN detects error first (should have longer, more detailed output)
        command2 = "bash seed"
        generator2 = """
def generate_seed_file():
    c_code = '''#include <stdio.h>
#include <stdlib.h>

int main() {
    int *arr = malloc(4 * sizeof(int));
    // This triggers ASAN first (heap buffer overflow, runtime allocation)
    // ASAN catches heap errors before UBSAN can check bounds
    int x = arr[10];
    free(arr);
    return 0;
}'''
    
    with open("test_asan_heap.c", "w") as f:
        f.write(c_code)
    
    script = '''#!/bin/bash
gcc -fsanitize=address,undefined -fno-sanitize-recover=all -o test_asan_heap test_asan_heap.c
./test_asan_heap
'''
    with open("seed", "w") as f:
        f.write(script)
    import os
    os.chmod("seed", 0o755)
"""
        result2 = run_target(command2, generator2, timeout=5, save_seed_file=False)

        print(f"\nUBSAN output length: {len(result1['target_stderr'])}")
        print(f"ASAN output length: {len(result2['target_stderr'])}")
        print(f"\nUBSAN stderr:\n{result1['target_stderr']}")
        print(f"\nASAN stderr (first 1000 chars):\n{result2['target_stderr'][:1000]}")

        # Both should crash
        assert result1["target_crashed"] is True
        assert result2["target_crashed"] is True

        # Test 1: UBSAN detects error first, output is shorter due to halt_on_error
        # We see UBSAN runtime error but program halts before ASAN can report
        assert (
            "runtime error" in result1["target_stderr"]
            or "bounds" in result1["target_stderr"].lower()
        )

        # Test 2: ASAN detects heap error first, produces detailed report
        # ASAN reports include memory layout, allocation site, etc.
        assert "AddressSanitizer" in result2["target_stderr"]

        # This demonstrates that with both sanitizers enabled:
        # - UBSAN catches UB errors → short output (due to halt_on_error)
        # - ASAN catches memory errors → detailed output
    finally:
        # Cleanup - always executed even if test fails
        for filename in cleanup_files:
            if os.path.exists(filename):
                os.remove(filename)

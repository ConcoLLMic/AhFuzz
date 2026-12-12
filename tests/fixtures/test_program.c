/*
 * Copyright (c) 2024 Test Author
 * This is a comprehensive test program for gcov coverage analysis
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Preprocessor macro definitions
#define MAX_SIZE 100
#define MIN(a, b) ((a) < (b) ? (a) : (b))

// Function declarations (global scope)
int add(int a, int b);
int subtract(int a, int b);
void print_result(int value);
static int multiply(int a, int b);

// extern declaration
extern char *optarg;

// typedef declarations
typedef int (*operation_func)(int, int);
typedef struct {
    int x;
    int y;
} Point;

// enum definition
enum Color {
    RED,
    GREEN,
    BLUE
};

// Global variable declarations
int global_counter = 0;
static int static_var = 42;
// SHOULD BE INCLUDED
// Function definition - add
int add(int a, int b) {
    // Single line comment
    return a + b;
}

// Function definition - subtract
int subtract(int a, int b) {
    /* Multi-line comment
       Testing gcov's handling of comments
       These lines should not be included in coverage */
    return a - b;
}

// Static function
static int multiply(int a, int b) {
    int result = a * b;
    return result;
}

// Print function
void print_result(int value) {
    printf("Result: %d\n", value);
}

// Function with switch-case
void process_color(enum Color color) {
    switch (color) {
        case RED:
            printf("Red\n");
            break;
        case GREEN:
            printf("Green\n");
            break;
        case BLUE:
            printf("Blue\n");
            break;
        default:
            printf("Unknown color\n");
            break;
    }
}

// Function with goto
int divide_with_check(int a, int b) {
    if (b == 0) {
        goto error;
    }
    return a / b;
    
error:
    printf("Division by zero!\n");
    return -1;
}

// Function with various control flow structures
void complex_control_flow(int n) {
    int i;
    
    // if-else statement
    if (n > 0) {
        printf("Positive\n");
    } else if (n < 0) {
        printf("Negative\n");
    } else {
        printf("Zero\n");
    }
    
    // for loop
    for (i = 0; i < n; i++) {
        printf("Loop %d\n", i);
        if (i > 5) {
            break;
        }
    }
    
    // while loop
    while (n > 0) {
        n--;
        if (n % 2 == 0) {
            continue;
        }
        printf("Odd: %d\n", n);
    }
    
    // do-while loop
    i = 0;
    do {
        i++;
    } while (i < 3);
}

// Function with strings and special characters
void test_strings() {
    // Strings containing comment syntax
    printf("This has // comment syntax\n");
    printf("This has /* comment */ syntax\n");
    
    // Character literals
    char c = ':';
    char d = ';';
    char e = '{';
    
    // Escape characters
    printf("Quote: \"\n");
    printf("Backslash: \\\n");
}

// Function with arrays and structures
void test_data_structures() {
    // Array declaration and initialization
    int arr[] = {1, 2, 3, 4, 5};
    int matrix[2][2] = {
        {1, 2},
        {3, 4}
    };
    
    // Structure declaration and initialization
    Point p1 = {10, 20};
    Point p2;
    p2.x = 30;
    p2.y = 40;
    
    // Pointer operations
    int *ptr = arr;
    int value = *ptr;
    
    // Using structure
    printf("Point: (%d, %d)\n", p1.x, p1.y);
}

// Function with ternary operator
int max_value(int a, int b) {
    return (a > b) ? a : b;
}

// Function with complex expressions
void test_expressions() {
    int a = 5, b = 10, c = 15;
    int result;
    
    // Multi-line expression
    result = a + 
             b + 
             c;
    
    // Compound assignment
    result += 10;
    result *= 2;
    
    // Logical operations
    if (a < b && b < c) {
        printf("Ordered\n");
    }
    
    // Bitwise operations
    int mask = 0xFF;
    result = a & mask;
    result = b | mask;
    result = c ^ mask;
    
    // Function pointer
    operation_func op = add;
    result = op(a, b);
}

// Function with uncovered branch
int test_uncovered_branch(int x) {
    if (x > 100) {
        // This branch will not be executed in tests
        return -1;
    }
    return x * 2;
}

// main function
int main(int argc, char *argv[]) {
    int result;
    
    // Command line argument check
    if (argc > 1) {
        printf("Program: %s\n", argv[0]);
    }
    
    // Call various functions
    result = add(10, 20);
    print_result(result);
    
    result = subtract(30, 15);
    print_result(result);
    
    result = multiply(5, 6);
    print_result(result);
    
    // Test switch-case
    process_color(RED);
    process_color(GREEN);
    
    // Test division
    result = divide_with_check(10, 2);
    print_result(result);
    
    // Test control flow
    complex_control_flow(3);
    
    // Test strings
    test_strings();
    
    // Test data structures
    test_data_structures();
    
    // Test expressions
    test_expressions();
    
    // Test max value
    result = max_value(10, 20);
    print_result(result);
    
    // Test partially covered function
    result = test_uncovered_branch(50);
    print_result(result);
    
    // Empty statement
    ;
    
    // Global variable usage
    global_counter++;
    printf("Counter: %d\n", global_counter);
    
    return 0;
}


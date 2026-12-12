def generate_seed_file():
    seed_file = open("seed", "w")
    seed_content = """/* Basic arithmetic with different operations */
10 + 5 * 2
100 / 4 - 3
2^8
sqrt(16)

/* Variables and scale */
x = 42
y = x / 7
scale = 3
22/7

/* Simple function */
define square(n) {
    return n * n
}
square(9)
square(x)

/* Conditional */
if (x > 30) {
    x * 2
} else {
    x / 2
}

quit
"""
    seed_file.write(seed_content)
    seed_file.close()

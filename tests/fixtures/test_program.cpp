/*
 * Copyright (c) 2024 Test Author
 * This is a comprehensive test program for C++ gcov coverage analysis
 */

#include <iostream>
#include <string>
#include <vector>
#include <memory>
#include <algorithm>
#include <stdexcept>

// Namespace definition
namespace TestNamespace {
    int helper_function(int x) {
        return x * 2;
    }
}

// Template function
template<typename T>
T max_value(T a, T b) {
    return (a > b) ? a : b;
}

// Template class
template<typename T>
class Container {
private:
    T value;
public:
    Container(T v) : value(v) {}
    T getValue() const { return value; }
    void setValue(T v) { value = v; }
};

// Base class
class Shape {
protected:
    std::string name;
    
public:
    Shape(const std::string& n) : name(n) {}
    
    virtual ~Shape() {
        // Virtual destructor
    }
    
    // Pure virtual function
    virtual double area() const = 0;
    
    // Virtual function
    virtual void print() const {
        std::cout << "Shape: " << name << std::endl;
    }
    
    std::string getName() const {
        return name;
    }
};

// Derived class - Rectangle
class Rectangle : public Shape {
private:
    double width;
    double height;
    
public:
    Rectangle(double w, double h) 
        : Shape("Rectangle"), width(w), height(h) {
        // Constructor with initializer list
    }
    
    double area() const override {
        return width * height;
    }
    
    void print() const override {
        std::cout << "Rectangle: " << width << "x" << height << std::endl;
    }
};

// Derived class - Circle
class Circle : public Shape {
private:
    double radius;
    static constexpr double PI = 3.14159265359;
    
public:
    explicit Circle(double r) : Shape("Circle"), radius(r) {}
    
    double area() const override {
        return PI * radius * radius;
    }
    
    void print() const override {
        std::cout << "Circle: radius=" << radius << std::endl;
    }
};

// Class with operator overloading
class Complex {
private:
    double real;
    double imag;
    
public:
    Complex(double r = 0.0, double i = 0.0) : real(r), imag(i) {}
    
    // Operator overloading
    Complex operator+(const Complex& other) const {
        return Complex(real + other.real, imag + other.imag);
    }
    
    Complex operator*(const Complex& other) const {
        return Complex(
            real * other.real - imag * other.imag,
            real * other.imag + imag * other.real
        );
    }
    
    friend std::ostream& operator<<(std::ostream& os, const Complex& c) {
        os << c.real << " + " << c.imag << "i";
        return os;
    }
};

// Function with exception handling
int safe_divide(int a, int b) {
    try {
        if (b == 0) {
            throw std::runtime_error("Division by zero");
        }
        return a / b;
    } catch (const std::runtime_error& e) {
        std::cerr << "Error: " << e.what() << std::endl;
        return -1;
    }
}

// Function with exception specification (C++11)
void no_throw_function() noexcept {
    std::cout << "This function doesn't throw" << std::endl;
}

// Function using STL containers
void test_stl_containers() {
    // Vector operations
    std::vector<int> numbers = {1, 2, 3, 4, 5};
    numbers.push_back(6);
    
    // Range-based for loop (C++11)
    for (const auto& num : numbers) {
        std::cout << num << " ";
    }
    std::cout << std::endl;
    
    // Lambda expression (C++11)
    auto square = [](int x) { return x * x; };
    
    // Algorithm with lambda
    std::for_each(numbers.begin(), numbers.end(), [](int& n) {
        n *= 2;
    });
}

// Function using smart pointers
void test_smart_pointers() {
    // unique_ptr
    std::unique_ptr<Rectangle> rect = std::make_unique<Rectangle>(5.0, 3.0);
    std::cout << "Rectangle area: " << rect->area() << std::endl;
    
    // shared_ptr
    std::shared_ptr<Circle> circle1 = std::make_shared<Circle>(2.5);
    std::shared_ptr<Circle> circle2 = circle1;  // Shared ownership
    
    std::cout << "Circle area: " << circle1->area() << std::endl;
}

// Function with auto and decltype (C++11)
void test_modern_features() {
    // auto keyword
    auto x = 42;
    auto y = 3.14;
    auto str = std::string("Hello");
    
    // decltype
    decltype(x) z = x + 10;
    
    // nullptr (C++11)
    int* ptr = nullptr;
    
    if (ptr == nullptr) {
        std::cout << "Pointer is null" << std::endl;
    }
}

// Function with move semantics
class MoveTest {
private:
    int* data;
    
public:
    MoveTest(int value) : data(new int(value)) {}
    
    // Move constructor (C++11)
    MoveTest(MoveTest&& other) noexcept : data(other.data) {
        other.data = nullptr;
    }
    
    // Move assignment (C++11)
    MoveTest& operator=(MoveTest&& other) noexcept {
        if (this != &other) {
            delete data;
            data = other.data;
            other.data = nullptr;
        }
        return *this;
    }
    
    ~MoveTest() {
        delete data;
    }
};

// Variadic template (C++11)
template<typename T>
void print_all(T value) {
    std::cout << value << std::endl;
}

template<typename T, typename... Args>
void print_all(T first, Args... args) {
    std::cout << first << ", ";
    print_all(args...);
}

// constexpr function (C++11)
constexpr int factorial(int n) {
    return n <= 1 ? 1 : n * factorial(n - 1);
}

// enum class (C++11)
enum class Status {
    Success,
    Error,
    Pending
};

void handle_status(Status status) {
    switch (status) {
        case Status::Success:
            std::cout << "Success!" << std::endl;
            break;
        case Status::Error:
            std::cout << "Error occurred" << std::endl;
            break;
        case Status::Pending:
            std::cout << "Pending..." << std::endl;
            break;
    }
}

// Function with default and deleted constructors
class SpecialMembers {
public:
    SpecialMembers() = default;
    SpecialMembers(const SpecialMembers&) = delete;
    SpecialMembers& operator=(const SpecialMembers&) = delete;
    SpecialMembers(SpecialMembers&&) = default;
    SpecialMembers& operator=(SpecialMembers&&) = default;
};

// Function with structured bindings (C++17)
std::pair<int, std::string> get_data() {
    return {42, "answer"};
}

void test_structured_binding() {
    auto [number, text] = get_data();
    std::cout << "Number: " << number << ", Text: " << text << std::endl;
}

// RAII pattern example
class FileWrapper {
private:
    FILE* file;
    
public:
    explicit FileWrapper(const char* filename) {
        file = fopen(filename, "r");
        if (!file) {
            throw std::runtime_error("Cannot open file");
        }
    }
    
    ~FileWrapper() {
        if (file) {
            fclose(file);
        }
    }
    
    // Prevent copying
    FileWrapper(const FileWrapper&) = delete;
    FileWrapper& operator=(const FileWrapper&) = delete;
};

// Function with nested classes
class Outer {
public:
    class Inner {
    private:
        int value;
    public:
        Inner(int v) : value(v) {}
        int getValue() const { return value; }
    };
    
    Inner createInner(int v) {
        return Inner(v);
    }
};

// Uncovered branches for testing
int test_uncovered_branches(int x) {
    if (x > 100) {
        // This branch will not be executed
        return -1;
    } else if (x < 0) {
        // This branch might not be executed
        return 0;
    }
    return x;
}

// Main function
int main(int argc, char* argv[]) {
    std::cout << "C++ Test Program" << std::endl;
    
    // Test template functions
    int max_int = max_value(10, 20);
    double max_double = max_value(3.14, 2.71);
    std::cout << "Max int: " << max_int << std::endl;
    
    // Test namespace
    int result = TestNamespace::helper_function(5);
    std::cout << "Helper result: " << result << std::endl;
    
    // Test polymorphism
    std::unique_ptr<Shape> rect = std::make_unique<Rectangle>(4.0, 5.0);
    std::unique_ptr<Shape> circle = std::make_unique<Circle>(3.0);
    
    rect->print();
    std::cout << "Rectangle area: " << rect->area() << std::endl;
    
    circle->print();
    std::cout << "Circle area: " << circle->area() << std::endl;
    
    // Test operator overloading
    Complex c1(3.0, 4.0);
    Complex c2(1.0, 2.0);
    Complex c3 = c1 + c2;
    std::cout << "Complex sum: " << c3 << std::endl;
    
    // Test exception handling
    result = safe_divide(10, 2);
    std::cout << "Division result: " << result << std::endl;
    
    result = safe_divide(10, 0);  // Will throw exception
    
    // Test STL containers
    test_stl_containers();
    
    // Test smart pointers
    test_smart_pointers();
    
    // Test modern features
    test_modern_features();
    
    // Test variadic templates
    print_all(1, 2, 3, 4, 5);
    
    // Test constexpr
    constexpr int fact5 = factorial(5);
    std::cout << "Factorial of 5: " << fact5 << std::endl;
    
    // Test enum class
    handle_status(Status::Success);
    handle_status(Status::Error);
    
    // Test structured binding
    test_structured_binding();
    
    // Test nested class
    Outer outer;
    Outer::Inner inner = outer.createInner(42);
    std::cout << "Inner value: " << inner.getValue() << std::endl;
    
    // Test uncovered branches
    result = test_uncovered_branches(50);
    std::cout << "Branch test result: " << result << std::endl;
    
    return 0;
}


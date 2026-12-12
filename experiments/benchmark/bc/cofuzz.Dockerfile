FROM cofuzz:latest

RUN apt-get update && apt-get install -y \
    texinfo ed file flex bison wget && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /

# Download and extract bc-1.08.2
RUN wget https://ftp.gnu.org/gnu/bc/bc-1.08.2.tar.gz && \
    tar -xzf bc-1.08.2.tar.gz && \
    rm bc-1.08.2.tar.gz

# cofuzz need three different instrumentations
RUN cp -r bc-1.08.2 /bc-cofuzz-trace
WORKDIR /bc-cofuzz-trace
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN CC=/workspace/CoFuzz/trace/build/clang-trace \
    CXX=/workspace/CoFuzz/trace/build/clang-trace++ \
    CFLAGS="-g -O2" \
    ./configure --disable-shared && \
    make clean && make -j$(nproc)

WORKDIR /
RUN cp -r bc-1.08.2 /bc-cofuzz-fuzzer
WORKDIR /bc-cofuzz-fuzzer
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN CC=/workspace/CoFuzz/fuzzer/afl-clang-fast \
    CXX=/workspace/CoFuzz/fuzzer/afl-clang-fast++ \
    AFL_USE_ASAN=1 \
    AFL_USE_UBSAN=1 \
    CFLAGS="-g -O2" \
    ./configure --disable-shared && \
    make clean && make -j$(nproc)

WORKDIR /
RUN cp -r bc-1.08.2 /bc-cofuzz-concolic
WORKDIR /bc-cofuzz-concolic
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN LD_LIBRARY_PATH="/workspace/CoFuzz/third_party/concolic/qsym:/workspace/CoFuzz/third_party/z3/build:${LD_LIBRARY_PATH}" \
    CC=/workspace/CoFuzz/third_party/concolic/qsym/symcc \
    CXX=/workspace/CoFuzz/third_party/concolic/qsym/sym++ \
    CFLAGS="-g -O0 -no-pie" \
    LDFLAGS="-L/workspace/CoFuzz/third_party/concolic/qsym -L/workspace/CoFuzz/third_party/z3/build -no-pie" \
    LIBS="-lc++ -lc++abi" \
    ./configure --disable-shared && \
    make clean && make -j$(nproc)

# gcov binary
WORKDIR /
RUN cp -r bc-1.08.2 /bc-gcov
WORKDIR /bc-gcov
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN PATH="/usr/bin:/bin:/usr/sbin:/sbin" \
    LD_LIBRARY_PATH="" \
    AFL_PATH="" \
    AS=/usr/bin/as \
    CC=gcc \
    CXX=g++ \
    CFLAGS="-fprofile-arcs -ftest-coverage -B/usr/bin/" \
    CXXFLAGS="-fprofile-arcs -ftest-coverage -B/usr/bin/" \
    LDFLAGS="-fprofile-arcs -ftest-coverage" \
    ./configure --disable-shared && \
    make clean && make -j$(nproc)
RUN mkdir -p bin && cp bc/bc bin/bc
RUN rm -rf /bc-1.08.2

RUN mkdir -p /seeds
RUN echo "2+2" > /seeds/init.txt

COPY run.sh /run.sh
RUN chmod +x /run.sh

COPY coverage.sh /coverage.sh
RUN chmod +x /coverage.sh

RUN mkdir -p /shared/cofuzz-cfg && \
    printf "[put]\ncofuzz_bin=/bc-cofuzz-concolic/bc/bc\ntrace_bin=/bc-cofuzz-trace/bc/bc\nargument=\n" > /shared/cofuzz-cfg/bc.cfg

ENV COFUZZ_FUZZER_BIN=/bc-cofuzz-fuzzer/bc/bc
ENV COFUZZ_TRACE_BIN=/bc-cofuzz-trace/bc/bc
ENV COFUZZ_CONCOLIC_BIN=/bc-cofuzz-concolic/bc/bc

WORKDIR /

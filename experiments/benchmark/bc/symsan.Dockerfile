FROM symsan AS symsan-builder

RUN apt-get update && apt-get install -y \
    texinfo bison automake wget && \
    rm -rf /var/lib/apt/lists/*

# Download and extract bc
WORKDIR /
RUN wget https://ftp.gnu.org/gnu/bc/bc-1.08.2.tar.gz && \
    tar -xzvf bc-1.08.2.tar.gz && \
    rm bc-1.08.2.tar.gz

# Build bc with SymSan instrumentation in the symsan environment
RUN cp -r bc-1.08.2 /bc-symsan
WORKDIR /bc-symsan
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in

# Configure and build with SymSan
RUN KO_CONFIG=1 \
    KO_CC=clang-14 \
    KO_CXX=clang++-14 \
    KO_USE_FASTGEN=1 \
    CC=/workdir/symsan/build/bin/ko-clang \
    CXX=/workdir/symsan/build/bin/ko-clang++ \
    ./configure --prefix=/usr/local
RUN KO_CC=clang-14 \
    KO_CXX=clang++-14 \
    KO_USE_FASTGEN=1 \
    CC=/workdir/symsan/build/bin/ko-clang \
    CXX=/workdir/symsan/build/bin/ko-clang++ \
    make -j$(nproc)
RUN mkdir -p bin && cp bc/bc bin/bc

# Also build gcov version here
RUN cp -r /bc-1.08.2 /bc-gcov
WORKDIR /bc-gcov
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN CC=gcc CXX=g++ \
    CFLAGS="-fprofile-arcs -ftest-coverage" \
    CXXFLAGS="-fprofile-arcs -ftest-coverage" \
    LDFLAGS="-fprofile-arcs -ftest-coverage" \
    ./configure --prefix=/usr/local && \
    make -j$(nproc)
RUN mkdir -p bin && cp bc/bc bin/bc

# switch to AFL++ base for the runtime environment
FROM aflplusplus AS aflplusplus-base

# Copy SymSan mutator library and dependencies
COPY --from=symsan-builder /workdir/symsan/build/bin/libSymSanMutator.so /workdir/symsan/build/bin/libSymSanMutator.so
COPY --from=symsan-builder /workdir/symsan/build/lib /workdir/symsan/build/lib
COPY --from=symsan-builder /usr/lib/x86_64-linux-gnu/libboost* /usr/lib/x86_64-linux-gnu/

# Copy the pre-built bc binaries from symsan stage
COPY --from=symsan-builder /bc-symsan /bc-symsan
COPY --from=symsan-builder /bc-gcov /bc-gcov

USER root

ENV DEBIAN_FRONTEND=noninteractive

# Install runtime dependencies for bc
RUN apt-get update && apt-get install -y \
    texinfo \
    libllvm14 \
    libgoogle-perftools-dev && \
    rm -rf /var/lib/apt/lists/*

# Build bc with AFL++ in the AFL++ environment
WORKDIR /
RUN wget https://ftp.gnu.org/gnu/bc/bc-1.08.2.tar.gz && \
    tar -xzvf bc-1.08.2.tar.gz && \
    rm bc-1.08.2.tar.gz

RUN cp -r bc-1.08.2 /bc-aflplusplus
WORKDIR /bc-aflplusplus
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN AFL_USE_ASAN=1 AFL_USE_UBSAN=1 CC=afl-cc CXX=afl-c++ ./configure --prefix=/usr/local
RUN AFL_USE_ASAN=1 AFL_USE_UBSAN=1 CC=afl-cc CXX=afl-c++ make -j$(nproc)
RUN mkdir -p bin && cp bc/bc bin/bc

# Clean up
RUN rm -rf /bc-1.08.2

# Prepare testing directory
COPY ./seeds /seeds
COPY ./run.sh /run.sh
COPY ./coverage.sh /coverage.sh

CMD ["/bin/bash"]

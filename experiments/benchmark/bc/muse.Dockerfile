FROM muse-common:latest

RUN apt-get update && apt-get install -y \
    texinfo bison automake libdbus-1-dev libssl-dev libibverbs-dev \
    && rm -rf /var/lib/apt/lists/*

# Download and extract bc
WORKDIR /
RUN wget https://ftp.gnu.org/gnu/bc/bc-1.08.2.tar.gz && \
    tar -xzf bc-1.08.2.tar.gz && rm bc-1.08.2.tar.gz

RUN mkdir -p /bc-muse /bc-gcov /bc-aflplusplus

# build with wllvm
RUN cp -r bc-1.08.2 /bc-wllvm
WORKDIR /bc-wllvm
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN export LLVM_COMPILER=clang && export CC=wllvm && export CXX=wllvm++ && \
    export CFLAGS="-g -fsanitize=address,undefined" && \
    ./configure --prefix=/bc-muse && make -j$(nproc) && make install

# extract bitcode
WORKDIR /bc-muse/bin
RUN extract-bc bc && mv bc.bc program.raw.bc && \
    opt -mem2reg -instnamer program.raw.bc -o program.bc

RUN /root/work/muse/AFL/afl-clang-fast program.bc -o program-afl -lm -fsanitize=address,undefined
RUN /root/work/muse/DynInstr/dyn-instr-clang program.bc -o program-dyninst -lm -fsanitize=address,undefined
RUN /root/work/muse/DynInstr/dyn-instr-clang -emit-llvm -c program.bc -o program-dyninst.bc -fsanitize=address,undefined

# SVF Build & Analysis
WORKDIR /root/work/muse
RUN ln -s svf-muse svf
WORKDIR /root/work/muse/svf/SVF
ENV LLVM_DIR=/usr/lib/llvm-4.0
ENV PATH=$PATH:/root/work/muse/svf/SVF/Release-build/bin
# Patch SVF
RUN sed -i 's/template class DomTreeNodeBase<GlobalBBCFGNode>;/namespace llvm { template class DomTreeNodeBase<GlobalBBCFGNode>; }/' lib/DMA/GlobalBBDomTree.cpp && \
    sed -i 's/template class DominatorTreeBase<GlobalBBCFGNode>;/namespace llvm { template class DominatorTreeBase<GlobalBBCFGNode>; }/' lib/DMA/GlobalBBDomTree.cpp
RUN mkdir -p Release-build && cd Release-build && cmake .. && make -j$(nproc)

# DMA Analysis
WORKDIR /bc-muse/bin
RUN python /root/work/muse/svf/SVF/dma_wrapper.py -fspta program-dyninst.bc -o program.reach -edge program.edge

ENV AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES=1 AFL_SKIP_CPUFREQ=1 AFL_NO_AFFINITY=1
# increased the timeout
RUN find /root/work/muse/coordinator -name "*.py" -print0 | xargs -0 sed -i "s/'100+'/'2000'/g"
RUN find /root/work/muse/coordinator -name "*.py" -print0 | xargs -0 sed -i 's/"100+"/"2000"/g'
RUN find /root/work/muse/coordinator -name "*.py" -print0 | xargs -0 sed -i 's/0.2s/2.0s/g'
WORKDIR /root/work/muse/coordinator/EdgeOracles
RUN sed -i 's/return len(self.input_to_edges_cache\[seed\])/return len(self.input_to_edges_cache.get(seed, []))/g' meuzz_oracle.py
RUN sed -i 's/edges = self.input_to_edges_cache\[seed\]/edges = self.input_to_edges_cache.get(seed, [])/g' meuzz_oracle.py

# use llvm-cov instead of gcov because of the build
RUN ln -sf /usr/bin/llvm-cov-4.0 /usr/bin/llvm-cov && \
    ln -sf /usr/bin/llvm-cov /usr/bin/gcov

# build gcov in place
RUN cp -r /bc-1.08.2/* /bc-gcov/
WORKDIR /bc-gcov
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN export CC=clang && export CXX=clang++ && \
    ./configure && \
    make -j$(nproc) CFLAGS="-fprofile-arcs -ftest-coverage -g" LDFLAGS="--coverage"

RUN mkdir -p bin && \
    cp bc/bc bin/bc && \
    ln -s bc bin/program

# AFL++ instrumented version
RUN cp -r /bc-1.08.2 /bc-aflplusplus-build
WORKDIR /bc-aflplusplus-build
RUN touch configure.ac aclocal.m4 configure Makefile.am Makefile.in
RUN export CC=/root/work/muse/AFL/afl-clang-fast && export CXX=/root/work/muse/AFL/afl-clang-fast++ && \
    ./configure --prefix=/bc-aflplusplus && make -j$(nproc) && make install

WORKDIR /bc-aflplusplus/bin
RUN ln -s bc program

COPY run.sh /run.sh
COPY coverage.sh /coverage.sh
COPY seeds /seeds

ENV MUSE_ROOT=/root/work/muse

RUN chmod +x /run.sh /coverage.sh
CMD ["/bin/bash"]

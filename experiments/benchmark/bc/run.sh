#!/bin/bash

if [[ $# -lt 1 ]]; then
    echo "Usage: $0 <TESTER_NAME> [timeout_seconds]"
    echo "TESTER_NAME: ['aflplusplus', 'ahfuzz', 'symsan_afl', 'cofuzz', 'muse']"
    exit 1
fi

TESTER_NAME="$1"
TIMEOUT_SECONDS="${2:-60}"
HOSTNAME_SHORT=$(hostname | cut -c 1-4)
CURRENT_TIME=$(date +%m%d%H%M)

echo "Using timeout of $TIMEOUT_SECONDS seconds for $TESTER_NAME."

export SHARED_DIR="/shared/${TESTER_NAME}-${CURRENT_TIME}-${HOSTNAME_SHORT}"
export INPUT="${SHARED_DIR}/input" 
export OUTPUT="${SHARED_DIR}/output" 

mkdir -p "$SHARED_DIR" "$INPUT" "$OUTPUT"

export SYMCC_FAIL_DIR="${OUTPUT}/symcc-fail"
export SYMSAN_FAIL_DIR="${OUTPUT}/symsan-fail"
export GCOV_ROOT="/bc-gcov"
export AFLPLUSPLUS_ROOT="/bc-aflplusplus"
if [[ "$TESTER_NAME" =~ ^ahfuzz ]]; then
    export BIN="bc/bc"
else
    export BIN="bin/bc"
fi

export EXEC_CMD="${EXEC_CMD:-}"
export TESTER_EXECUTE_ARGS=""
export GCOVE_EXECUTE_ARGS="<"

if [[ "$TESTER_NAME" =~ ^ahfuzz ]]; then
    export LOG_FILE="${SHARED_DIR}/execution_command.log"
else
    export LOG_FILE="${OUTPUT}/execution_command.log"
fi

# --- SEED SETUP (Race Condition Safe) ---
if [ -z "$(ls -A $INPUT)" ] && compgen -G "/seeds/*" > /dev/null; then
    cp -r /seeds/* "$INPUT/"
fi

# Copy run script if it exists
if [[ "$TESTER_NAME" =~ ^ahfuzz ]]; then
    [[ -f /run.sh ]] && cp /run.sh "${SHARED_DIR}/run.sh"
else
    [[ -f /run.sh ]] && cp /run.sh "${OUTPUT}/run.sh"
fi

{
    echo "Executing command: $0 $*"
    echo "Container ID: $HOSTNAME"
    echo "Output Directory: $OUTPUT"
    echo "Start time: $(date)"
} >> "$LOG_FILE"

setup_concolic_environment() {
    echo "Setting up Concolic environment"
    if pushd /concolic-agent > /dev/null; then
        pip install --break-system-packages --ignore-installed -r requirements.txt > /dev/null 2>&1
        pip install --break-system-packages --ignore-installed -r requirements-dev.txt > /dev/null 2>&1
        popd > /dev/null
    fi
}

# run_concolic [selection] [plateau_slot]
# Args:
#   $1 - selection: llm, random, dfs (default: dfs)
#   $2 - plateau_slot: plateau detection slot (default: empty)
run_concolic() {
    local CONCOLIC_SELECTION="${1:-dfs}"
    local CONCOLIC_PLATEAU_SLOT="$2"
    
    echo "Running with Concolic (selection=$CONCOLIC_SELECTION, plateau_slot=$CONCOLIC_PLATEAU_SLOT)"
    
    local PLATEAU_PARAM=""
    [[ -n "$CONCOLIC_PLATEAU_SLOT" ]] && PLATEAU_PARAM="--plateau_slot $CONCOLIC_PLATEAU_SLOT"

    local PROJECT_DIR="$GCOV_ROOT"
    local EXEC_CMD_PARAM="$BIN $GCOVE_EXECUTE_ARGS seed"

    # Build the full command
    local ACE_CMD="python3 ACE.py run"
    ACE_CMD+=" --project_dir $PROJECT_DIR"
    ACE_CMD+=" --seed_file $INPUT/in"
    ACE_CMD+=" --exec_cmd \"$EXEC_CMD_PARAM\""
    ACE_CMD+=" --timeout 10"
    ACE_CMD+=" --out $OUTPUT"
    ACE_CMD+=" --selection $CONCOLIC_SELECTION"
    ACE_CMD+=" --afl_config afl_config.json"
    [[ -n "$PLATEAU_PARAM" ]] && ACE_CMD+=" $PLATEAU_PARAM"
    ACE_CMD+=" --ext_cov"

    echo "$ACE_CMD" >> "$LOG_FILE"

    setup_concolic_environment

    if cd /concolic-agent; then
        timeout -k 10 "$TIMEOUT_SECONDS" bash -c "$ACE_CMD" > /dev/null 2>&1
    fi
    export QUEUE_DIR="$OUTPUT"
}

run_symsan_afl() {
    echo "Running with AFL++ and SymSan hybrid mode"
    echo "Setting up AFL++ with SymSan custom mutator" >> "$LOG_FILE"
    
    export AFL_CUSTOM_MUTATOR_LIBRARY=/workdir/symsan/build/bin/libSymSanMutator.so
    export SYMSAN_TARGET=/bc-symsan/bin/bc
    export AFL_DISABLE_TRIM=1
    export LD_LIBRARY_PATH=/workdir/symsan/build/lib:${LD_LIBRARY_PATH:-}
    
    export AFL_SKIP_CPUFREQ=1
    [[ -n "${CPU_ID:-}" ]] && export AFL_TRY_AFFINITY="$CPU_ID"
    
    if cd "${AFLPLUSPLUS_ROOT}"; then
        export EXEC_TIME="${EXEC_TIME:-50}"
        local AFL_CMD="afl-fuzz -i $INPUT -o $OUTPUT -S default -t $EXEC_TIME -- ${AFLPLUSPLUS_ROOT}/${BIN} ${TESTER_EXECUTE_ARGS}"
        
        {
            echo "$AFL_CMD"
            echo "AFL_CUSTOM_MUTATOR_LIBRARY=${AFL_CUSTOM_MUTATOR_LIBRARY}"
            echo "SYMSAN_TARGET=${SYMSAN_TARGET}"
        } >> "$LOG_FILE"

        timeout -k 10 "$TIMEOUT_SECONDS" bash -c "$AFL_CMD" >> "${OUTPUT}/symsan_afl.log" 2>&1
    fi
    export QUEUE_DIR="$OUTPUT/default/queue"
}

run_cofuzz() {
    echo "Running with CoFuzz"
    echo "Setting up CoFuzz hybrid fuzzing framework" >> "$LOG_FILE"
    mkdir -p "$OUTPUT" "/shared/cofuzz-cfg"
    local CFG_FILE="/shared/cofuzz-cfg/bc_${HOSTNAME_SHORT}.cfg"

    cat > "$CFG_FILE" << EOF
[put]
cohuzz_bin=$COFUZZ_CONCOLIC_BIN
trace_bin=$COFUZZ_TRACE_BIN
argument=@@
EOF

    echo "Starting CoFuzz manually to ensure unique paths..." >> "$LOG_FILE"
    cd /workspace/CoFuzz
    
    timeout $TIMEOUT_SECONDS fuzzer/afl-fuzz -S afl -m none -i $INPUT -o $OUTPUT -- $COFUZZ_FUZZER_BIN &
    AFL_PID=$!
    sleep 5
    timeout $TIMEOUT_SECONDS python3 src/cofuzz.py -o $OUTPUT -a afl -c $CFG_FILE &
    COFUZZ_PID=$!
    
    wait $AFL_PID
    wait $COFUZZ_PID
    export QUEUE_DIR="$OUTPUT/afl/queue"
}

run_aflplusplus() {
    echo "Running with AFL++ (Parallel Mode - 2 instances)"
    export AFL_SKIP_CPUFREQ=1
    [[ -n "${CPU_ID:-}" ]] && export AFL_TRY_AFFINITY="$CPU_ID"
    
    if cd "${AFLPLUSPLUS_ROOT}"; then
        export EXEC_TIME="${EXEC_TIME:-50}"
        
        # Master instance
        local AFL_CMD_MASTER="afl-fuzz -i $INPUT -o $OUTPUT -M master -t $EXEC_TIME -- ${AFLPLUSPLUS_ROOT}/${BIN} ${TESTER_EXECUTE_ARGS}"
        
        # Slave instance
        local AFL_CMD_SLAVE="afl-fuzz -i $INPUT -o $OUTPUT -S slave -t $EXEC_TIME -- ${AFLPLUSPLUS_ROOT}/${BIN} ${TESTER_EXECUTE_ARGS}"
        
        echo "Starting AFL++ Master: $AFL_CMD_MASTER" >> "$LOG_FILE"
        echo "Starting AFL++ Slave: $AFL_CMD_SLAVE" >> "$LOG_FILE"

        # Start master instance in background
        timeout -k 10 "$TIMEOUT_SECONDS" bash -c "$AFL_CMD_MASTER" >> "${OUTPUT}/aflplusplus-master.log" 2>&1 &
        MASTER_PID=$!
        
        # Give master a moment to initialize
        sleep 5
        
        # Start slave instance in background
        timeout -k 10 "$TIMEOUT_SECONDS" bash -c "$AFL_CMD_SLAVE" >> "${OUTPUT}/aflplusplus-slave.log" 2>&1 &
        SLAVE_PID=$!
        
        # Wait for both instances to complete
        wait $MASTER_PID
        wait $SLAVE_PID
    fi
    export QUEUE_DIR="$OUTPUT/master/queue"
}

run_muse() {
    echo "Running with MUSE"
    
    if [ -z "$(ls -A $INPUT)" ]; then
       echo "ERROR: Input directory $INPUT is empty. AFL needs seeds to start." >> "$LOG_FILE"
       exit 1
    fi

    local CONFIG_PATH="/tmp/muse_config.ini"

    # generate a program specific config    
    echo "[moriarty]" > "$CONFIG_PATH"
    echo "target_bin = /bc-aflplusplus/bin/program" >> "$CONFIG_PATH"
    echo "sync_dir = ${OUTPUT}/sync" >> "$CONFIG_PATH"
    echo "bitmodel = 64" >> "$CONFIG_PATH"
    echo "max_explorer_instance = 1" >> "$CONFIG_PATH"
    echo "batch_run_input_num = 1" >> "$CONFIG_PATH"
    echo "only_count_se_cov = true" >> "$CONFIG_PATH"
    echo "" >> "$CONFIG_PATH"

    echo "[afl]" >> "$CONFIG_PATH"
    echo "root = /root/work/muse/AFL/" >> "$CONFIG_PATH"
    echo "in_dir = ${INPUT}" >> "$CONFIG_PATH"
    echo "slave_num = 1" >> "$CONFIG_PATH"
    echo "use_ui = 0" >> "$CONFIG_PATH"
    echo "timeout = 2000" >> "$CONFIG_PATH"
    echo "" >> "$CONFIG_PATH"

    echo "[qsym conc_explorer]" >> "$CONFIG_PATH"
    echo "name = qsym" >> "$CONFIG_PATH"
    echo "cmd = /bc-muse/bin/program-dyninst" >> "$CONFIG_PATH"
    echo "qsym_seed_dir = ${OUTPUT}/qsym_in" >> "$CONFIG_PATH"
    echo "max_time_per_seed = 90" >> "$CONFIG_PATH"
    echo "" >> "$CONFIG_PATH"

    echo "[switch oracle]" >> "$CONFIG_PATH"
    echo "strategy = random" >> "$CONFIG_PATH"
    echo "" >> "$CONFIG_PATH"

    echo "[edge oracle]" >> "$CONFIG_PATH"
    echo "heuristics = meuzz" >> "$CONFIG_PATH"
    echo "meuzz_model_file = ${OUTPUT}/.meuzz_model" >> "$CONFIG_PATH"
    echo "meuzz_variant = online_learning" >> "$CONFIG_PATH"
    echo "" >> "$CONFIG_PATH"

    echo "[auxiliary info]" >> "$CONFIG_PATH"
    echo "bbl_cov_map = /bc-muse/bin/program.reach.cov" >> "$CONFIG_PATH"
    echo "bbl_bug_map = /bc-muse/bin/program.reach.bug" >> "$CONFIG_PATH"
    echo "pair_edge_file = /bc-muse/bin/program.edge" >> "$CONFIG_PATH"
    
    echo "cov_edge_file = ${OUTPUT}/.coverage_combination" >> "$CONFIG_PATH"
    echo "replay_prog_cmd = /bc-muse/bin/program-dyninst" >> "$CONFIG_PATH"
    echo "data_store_file = ${OUTPUT}/.meuzz" >> "$CONFIG_PATH"

    setup_concolic_environment
    
    mkdir -p "${OUTPUT}/sync"
    mkdir -p "${OUTPUT}/qsym_in"

    # start muse coordinator
    echo "Starting MUSE coordinator..." >> "$LOG_FILE"
    cd /muse
    
    timeout -k 10 "$TIMEOUT_SECONDS" python coordinator.py \
        -t "/bc-muse" \
        -c "$CONFIG_PATH" \
        >> "${OUTPUT}/muse.log" 2>&1
    
    export QUEUE_DIR="$OUTPUT/sync/master/queue"
}


case "$TESTER_NAME" in
    "aflplusplus") run_aflplusplus ;;
    "ahfuzz") run_concolic "llm" "30" ;;
    "symsan_afl") run_symsan_afl ;;
    "cofuzz")     run_cofuzz ;;
    "muse")       run_muse ;;
    *)            echo "Unknown tester: $TESTER_NAME" ;;
esac

if [[ $? -eq 124 ]]; then
    echo "Testing timed out after $TIMEOUT_SECONDS seconds."
else
    echo "Testing completed."
fi

if [[ "$TESTER_NAME" == "symsan_afl" || "$TESTER_NAME" == "cofuzz" || "$TESTER_NAME" == "aflplusplus" || "$TESTER_NAME" == "muse" ]]; then
    
    if [[ ! -d "$QUEUE_DIR" ]]; then
       if [[ -d "$OUTPUT/queue" ]]; then QUEUE_DIR="$OUTPUT/queue"; 
       elif [[ -d "$OUTPUT/master/queue" ]]; then QUEUE_DIR="$OUTPUT/master/queue";
       elif [[ -d "$OUTPUT/afl_workdir/queue" ]]; then QUEUE_DIR="$OUTPUT/afl_workdir/queue";
       fi
    fi

    echo "Running coverage collection..." >> "$LOG_FILE"

    # Reset GCOV
    cd "$GCOV_ROOT" || exit 1
    find . -name "*conftest*" -delete
    find . -name "*.gcda" -delete 2>/dev/null
    
    COV_FILE="$OUTPUT/coverage.csv"
    echo "Time,l_per,l_abs,b_per,b_abs,covered_times_of_line" > "$COV_FILE"

    last_cov_time=0

    # Sort seeds by time
    mapfile -t input_seeds < <(cd "$INPUT" && find . -maxdepth 1 -type f -not -name '.*' -printf '%T@ %p\n' | sort -n | cut -d' ' -f2- | sed "s|^./|$INPUT/|" )
    mapfile -t queue_seeds < <(cd "$QUEUE_DIR" && find . -maxdepth 1 -type f -not -name '.*' -printf '%T@ %p\n' | sort -n | cut -d' ' -f2- | sed "s|^./|$QUEUE_DIR/|" )
    
    # For AFL++ parallel mode, also collect seeds from slave queue
    if [[ "$TESTER_NAME" == "aflplusplus" ]] && [[ -d "$OUTPUT/slave/queue" ]]; then
        mapfile -t slave_seeds < <(cd "$OUTPUT/slave/queue" && find . -maxdepth 1 -type f -not -name '.*' -printf '%T@ %p\n' | sort -n | cut -d' ' -f2- | sed "s|^./|$OUTPUT/slave/queue/|" )
        seeds=("${input_seeds[@]}" "${queue_seeds[@]}" "${slave_seeds[@]}")
    else
        seeds=("${input_seeds[@]}" "${queue_seeds[@]}")
    fi

    total_seeds_count=${#seeds[@]}
    input_seeds_count=${#input_seeds[@]}
    current_seed_index=0

    for seed in "${seeds[@]}"; do
        [[ -f "$seed" ]] || continue
        time=$(stat -c %Y "$seed")
        
        current_seed_index=$((current_seed_index + 1))
        
        # Execute
        timeout 1s bash -c "${GCOV_ROOT}/${BIN} ${GCOVE_EXECUTE_ARGS} $seed > /dev/null 2>&1"

        # Sample coverage: if input seed OR >2 seconds elapsed OR first run
        if [ $current_seed_index -le $input_seeds_count ] || [ $((time - last_cov_time)) -gt 2 ] || [ $last_cov_time -eq 0 ]; then
            cov_data=$(bash /coverage.sh)
            echo "$time,$cov_data" >> "$COV_FILE"
            last_cov_time=$time
        fi
    done

    # Final capture - only if not already captured (avoids duplicate)
    if [ $((time - last_cov_time)) -gt 2 ]; then
        cov_data=$(bash /coverage.sh)
        echo "$time,$cov_data" >> "$COV_FILE"
    fi
    
    echo "Coverage collection completed. Results in $COV_FILE"
fi


cd $GCOV_ROOT

SRC_FILES=$(find . -type f \( -name "*.c" -o -name "*.cpp" -o -name "*.cc" -o -name "*.cxx" -o -name "*.h" -o -name "*.hpp" -o -name "*.hxx" \))

for src in $SRC_FILES; do
    echo "Checking coverage for $src"
    # get the dir of the src file and the basename
    src_dir=$(dirname "$src")
    basename=$(basename "$src")
    cd "$src_dir"

    output=$(gcov -r -b -o . "$basename" 2>&1)

    echo "$output"
    
    # check if the file has coverage
    if echo "$output" | grep "Lines executed:0.00%"; then
        echo "No coverage, skipping: $src"
        rm "$basename.gcov"
    fi
    
    cd $GCOV_ROOT
done

mkdir -p "$OUTPUT/gcov"
find . -name "*.gcov" -type f -exec cp --parents {} "$OUTPUT/gcov/" \;

echo "Coverage collection completed."

# Permissions fix: change ownership to host user so files are accessible on host
chown -R "${HOST_UID:-1000}:${HOST_GID:-1000}" "$SHARED_DIR" 2>/dev/null

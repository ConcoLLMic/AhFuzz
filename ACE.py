"""

ConcoLLMic - Agentic Concolic Execution

For more details, visit
https://github.com/ConcoLLMic/ConcoLLMic

=================================================

ACE.py: Main entry point for the ConcoLLMic tool.

"""

import argparse
import atexit
import os
import signal
import sys
import time

from loguru import logger

from app.commands.instrument import instrument_code, setup_instrument_parser
from app.commands.instrument_data import (
    collect_instrument_data,
    setup_instrument_data_parser,
)
from app.commands.replay import replay_test_case, setup_replay_parser
from app.commands.run import TestCaseSelection, run_concolic_execution, setup_run_parser
from app.commands.run_data import collect_run_data, setup_run_data_parser
from app.model.common import set_model
from app.model.register import register_all_models
from app.utils.log_summary import print_log_summary, set_log_file_path
from app.utils.utils import get_generator_from_seed

# Global variables for logging
LOG_DIR = "logs"


def setup_logging(log_dir: str) -> str:

    LOG_FILE_PREFIX = "ConcoLLMic"
    LOG_TIMESTAMP = time.strftime("%Y%m%d_%H%M%S")
    LOG_FILENAME = f"{LOG_FILE_PREFIX}_{LOG_TIMESTAMP}.log"
    """Setup logging configuration"""
    logger.configure(
        handlers=[
            {
                "sink": sys.stdout,
                "level": "INFO",
            }  # Modified the default log output level to INFO
        ]
    )

    log_file_path = os.path.abspath(os.path.join(log_dir, LOG_FILENAME))

    # Add file handler
    logger.add(
        log_file_path,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}",
        level="TRACE",
        encoding="utf-8",
    )

    return log_file_path


def signal_handler(signum, frame):
    """Handle termination signals"""
    logger.info(
        "\033[1;34mReceived termination signal, exiting...\033[0m"
    )  # Bold blue for termination message
    print_log_summary()
    sys.exit(0)


def setup_model():
    """Setup and initialize model"""
    register_all_models()
    set_model("claude-sonnet-5")


def initialize_settings(log_dir: str = LOG_DIR):
    """Initialize settings"""
    # Setup model
    setup_model()

    # Setup logging
    log_file_path = setup_logging(log_dir)
    set_log_file_path(
        log_file_path
    )  # Store in shared module for access by other modules

    # Setup exception hook to log uncaught exceptions
    def exception_handler(exc_type, exc_value, exc_traceback):
        """Handle uncaught exceptions and log them"""
        logger.opt(exception=(exc_type, exc_value, exc_traceback)).error(
            "Uncaught exception:"
        )
        # Call the default exception handler
        sys.__excepthook__(exc_type, exc_value, exc_traceback)

    # Register the exception hook
    sys.excepthook = exception_handler

    # Register signal/exit handler
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    atexit.register(print_log_summary)


def parse_arguments():
    """Parse command line arguments"""
    parser = argparse.ArgumentParser(
        description="ConcoLLMic - Agentic Concolic Execution"
    )

    # Create subparsers for commands
    subparsers = parser.add_subparsers(dest="command", help="command to execute")

    # Setup subcommand parsers
    setup_instrument_parser(subparsers)
    setup_run_parser(subparsers)
    setup_instrument_data_parser(subparsers)
    setup_run_data_parser(subparsers)
    setup_replay_parser(subparsers)
    return parser.parse_args()


def main():
    """Main entry point"""
    args = parse_arguments()

    if args.command == "instrument":
        initialize_settings()

        # Perform instrumentation phase
        instrument_code(
            src_dir=os.path.normpath(args.src_dir),
            out_dir=os.path.normpath(args.out_dir),
            instr_languages=args.instr_languages,
            exclude_dirs=args.exclude_dirs,
            parallel_num=args.parallel_num,
            chunk_size=args.chunk_size,
        )

    elif args.command == "run":

        out_dir = os.path.normpath(args.out)

        try:
            os.makedirs(out_dir, exist_ok=False)
        except FileExistsError:
            # check if the directory is empty (ignore empty subdirectories)
            if os.path.exists(out_dir):
                is_empty = True
                for root, dirs, files in os.walk(out_dir):
                    if files:  # if there are files, the directory is not empty
                        is_empty = False
                        break
                if not is_empty:
                    raise Exception("Output directory is not empty")

        initialize_settings(log_dir=out_dir)

        logger.info(f'Concolic execution command: {" ".join(sys.argv)}')

        # Process arguments: handle three cases:
        # 1. resume_in: resume from previous run
        # 2. execution_cmd + seed_generator: use provided seed generator
        # 3. execution_cmd + seed_file: generate seed generator from seed file
        execution_cmd = None
        seed_generator_code = None
        resume_in = None

        if args.resume_in:
            resume_in = os.path.normpath(args.resume_in)
        elif args.exec_cmd:
            execution_cmd = args.exec_cmd
            if args.seed_generator and args.seed_file:
                logger.error(
                    "When using --exec_cmd, only one of --seed_generator or --seed_file should be provided"
                )
                sys.exit(1)
            elif args.seed_generator:
                # Case 2: Read seed generator from file
                seed_generator_path = os.path.normpath(args.seed_generator)
                with open(seed_generator_path) as f:
                    seed_generator_code = f.read()
            elif args.seed_file:
                # Case 3: Generate seed generator from seed file
                seed_file_path = os.path.normpath(args.seed_file)
                try:
                    # Try to read as text file first
                    with open(seed_file_path) as f:
                        seed_file_content = f.read()
                except UnicodeDecodeError:
                    # Fall back to binary mode for non-text files
                    with open(seed_file_path, "rb") as f:
                        seed_file_content = f.read()
                seed_generator_code = get_generator_from_seed(seed_file_content)
            else:
                logger.error(
                    "When using --execution_cmd, either --seed_generator or --seed_file must be provided"
                )
                sys.exit(1)
        else:
            logger.error(
                "At least one of --resume_in or --exec_cmd should be provided. Run `run --help` for more information."
            )
            sys.exit(1)

        # Perform concolic execution phase
        run_concolic_execution(
            project_dir=os.path.normpath(args.project_dir),
            out_dir=out_dir,
            test_selection=TestCaseSelection(args.selection),
            timeout=args.timeout,
            initial_seed_generator=seed_generator_code,
            initial_execution=execution_cmd,
            rounds=args.rounds,
            resume_in=resume_in,
            plateau_slot=args.plateau_slot,
            parallel_num=args.parallel_num,
            external_instr=args.ext_cov,
            cov_interval=args.cov_interval,
            afl_config=args.afl_config,
        )

    elif args.command == "instrument_data":
        # Collect and analyze cost statistics
        collect_instrument_data(
            directory=os.path.normpath(args.directory),
            extensions=args.extensions,
            output=os.path.normpath(args.output) if args.output else None,
        )

    elif args.command == "run_data":
        # Collect and analyze cost statistics
        collect_run_data(
            out_dir=os.path.normpath(args.out_dir),
            print_tokens=args.print_tokens,
        )

    elif args.command == "replay":
        # Replay test cases
        replay_test_case(
            out_dir=os.path.normpath(args.out_dir),
            project_dir=os.path.normpath(args.project_dir),
            timeout=args.timeout,
            cov_script=os.path.normpath(args.cov_script) if args.cov_script else None,
            output_file=(
                os.path.normpath(args.output_file) if args.output_file else None
            ),
        )

    else:
        logger.error(
            "Please specify a command: instrument, run, instrument_data, run_data, or replay"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()

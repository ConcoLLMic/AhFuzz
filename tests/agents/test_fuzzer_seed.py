import os
import shutil
import tempfile

import pytest

from app.agents.fuzzer_seed import FuzzerSeedManager


class TestFuzzerSeed:
    @pytest.fixture
    def temp_dir(self):
        temp_dir = tempfile.mkdtemp()
        yield temp_dir
        shutil.rmtree(temp_dir)

    @pytest.fixture
    def sample_delta_cov_lines(self):
        return [
            "# header comment",
            "id:000035,hash:deadbeef, 0, /proj/src/a.c, function, foo()",
            "id:000035,hash:deadbeef, 0, /proj/src/a.c, line, 10",
            "id:000001,hash:cafebabe, 1, /proj/src/a.c, function, bar",
            "id:000001,hash:cafebabe, 1, /proj/src/a.c, line, 20",
            "id:000002,hash:feedface, 2, /proj/src/b.c, line, 42",
            "id:000002,hash:feedface, 2, /proj/src/b.c, line, 43",
            "id:000002,hash:feedface, 2, /proj/src/b.c, line, 44",
            "id:000003,hash:feedface, 3, /proj/src/b.c, line, 45",
            "not_an_id,hash:x, 0, /proj/src/a.c, line, 30",  # malformed entries
            "id:000035,time:0,execs:0,orig:in, 0, /proj/src/a.c, somethingelse, value",
            "id:000386,src:000000,time:11398,execs:9342,op:havoc,rep:5, 0, /proj/src/a.c, function, __foo__",
            "id:000393,src:000000,time:11652,execs:9665,op:havoc,rep:9,+cov, 0, /proj/src/b.c, line, 10",
        ]

    def test_add_from_lines_and_queries(self, sample_delta_cov_lines):
        idx = FuzzerSeedManager(".", "")
        idx.add_from_lines(sample_delta_cov_lines)

        # function queries
        assert idx.get_seeds_for_function("/proj/src/a.c", "foo") == {
            "id:000035,hash:deadbeef"
        }
        assert idx.get_seeds_for_function("/proj/src/a.c", "bar") == {
            "id:000001,hash:cafebabe"
        }
        assert idx.get_seeds_for_function("/proj/src/a.c", "baz") == set()
        assert idx.get_seeds_for_function("/proj/src/a.c", "__foo__") == {
            "id:000386,src:000000,time:11398,execs:9342,op:havoc,rep:5"
        }
        assert idx.get_seeds_for_function("/proj/src/b.c", "__foo__") == set()

        one = idx.get_one_seed_for_function("/proj/src/a.c", "foo()")
        assert one in {"id:000035,hash:deadbeef"}

        # line queries
        assert idx.get_seeds_for_line("/proj/src/a.c", 10) == {
            "id:000035,hash:deadbeef"
        }
        assert idx.get_seeds_for_line("/proj/src/b.c", 10) == {
            "id:000393,src:000000,time:11652,execs:9665,op:havoc,rep:9,+cov"
        }
        assert idx.get_seeds_for_line("/proj/src/a.c", 20) == {
            "id:000001,hash:cafebabe"
        }
        assert idx.get_seeds_for_line("/proj/src/b.c", 42) == {
            "id:000002,hash:feedface"
        }
        assert idx.get_seeds_for_line("/proj/src/a.c", 999) == set()

        one_line = idx.get_one_seed_for_line("/proj/src/a.c", 10)
        assert one_line in {"id:000035,hash:deadbeef"}

        # Test single line
        r1 = idx.get_one_seed_for_line_range("/proj/src/a.c", 10, 10)
        assert r1 is not None
        seed_id, covered_lines = r1
        assert seed_id == "id:000035,hash:deadbeef"
        assert covered_lines == {10}

        # Test range where one seed covers more lines
        # id:000002 covers lines 42,43,44 (3 lines in range 43-50)
        # id:000003 covers line 45 (1 line in range 43-50)
        r2 = idx.get_one_seed_for_line_range("/proj/src/b.c", 43, 50)
        assert r2 is not None
        seed_id, covered_lines = r2
        assert seed_id == "id:000002,hash:feedface"
        assert covered_lines == {43, 44}

        # Test range with swapped start/end
        r3 = idx.get_one_seed_for_line_range("/proj/src/a.c", 20, 15)
        assert r3 is not None
        seed_id, covered_lines = r3
        assert seed_id == "id:000001,hash:cafebabe"
        assert covered_lines == {20}

        # Test range with no coverage
        r4 = idx.get_one_seed_for_line_range("/proj/src/a.c", 1000, 2000)
        assert r4 is None

        # Test non-existent file
        r5 = idx.get_one_seed_for_line_range("/proj/src/nonexistent.c", 1, 10)
        assert r5 is None

    def test_add_from_file(self, temp_dir, sample_delta_cov_lines):
        # write a temporary id-delta-cov style file
        fp = os.path.join(temp_dir, "id-delta-cov")
        with open(fp, "w", encoding="utf-8") as f:
            for line in sample_delta_cov_lines:
                f.write(line + "\n")

        idx = FuzzerSeedManager(".", "")
        idx.add_from_file(fp)

        assert idx.get_seeds_for_function("/proj/src/a.c", "foo()") == {
            "id:000035,hash:deadbeef"
        }
        assert idx.get_seeds_for_line("/proj/src/b.c", 42) == {
            "id:000002,hash:feedface"
        }

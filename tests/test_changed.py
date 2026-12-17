#
#  test_changed.py
#  snicholls-tooling
#
#  Copyright 2010-2026 Saxon Herschel Nicholls
#
#  changed_since_green.py on a small git repository made per test: what a change selects, what runs everything,
#  what reaches nothing, and how --ci chooses from the GitHub event.
#
#      python3 -m unittest discover -s tests -v
#

import io
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from unittest import mock

TOOLING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(TOOLING, "scripts"))

import changed_since_green  # noqa: E402

FILES = {
    "tooling.conf": """\
        include_root = include/lib
        changed.all = tests/fixtures
        changed.line_only.tests = tests/CMakeLists.txt ^\\s*[\\w/]+_test\\.cpp\\)?\\s*$
        """,
    "CMakeLists.txt": "project(lib\n    VERSION 1.0.0)\n",
    "README.md": "# lib\n",
    "include/lib/a.hpp": "#pragma once\n",
    "include/lib/b.hpp": "#pragma once\n#include <lib/a.hpp>\n",
    "include/lib/c.hpp": "#pragma once\n",
    "include/lib/d.hpp": '#pragma once\n#include "b.hpp"\n',
    "tests/CMakeLists.txt": "add(\n    a_test.cpp\n    c_test.cpp)\n",
    "tests/a_test.cpp": "#include <lib/a.hpp>\n",
    "tests/c_test.cpp": '#include "lib/c.hpp"\n#include "helpers.hpp"\n',
    "tests/helpers.hpp": "#pragma once\n",
    "tests/fixtures/data.txt": "1\n",
    "demos/d_demo.cpp": "#include <lib/d.hpp>\n",
}


class ChangedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "repo")
        for rel, text in FILES.items():
            self.write(rel, text)
        self.git("init", "-q", "-b", "main")
        self.commit("v1.0.0")
        self.git("tag", "v1.0.0")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        return subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True, text=True,
                              env=env).stdout

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(text))

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run_tool(self, *args, env=None):
        out = io.StringIO()
        with mock.patch.dict(os.environ, env or {}, clear=False), redirect_stdout(out):
            self.assertEqual(changed_since_green.main(["--root", self.root, *args]), 0)
        text = out.getvalue().strip()
        return text if text in ("", "ALL") else text.split(";")

    def test_a_header_selects_what_reaches_it(self):
        self.write("include/lib/a.hpp", "#pragma once\nint a;\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"),
                         ["demos/d_demo.cpp", "include/lib/a.hpp", "include/lib/b.hpp", "include/lib/d.hpp",
                          "tests/a_test.cpp"])

    def test_quoted_includes_resolve_beside_the_file(self):
        self.write("tests/helpers.hpp", "#pragma once\nint h;\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), ["tests/c_test.cpp"])

    def test_committed_changes_with_to(self):
        self.write("include/lib/c.hpp", "#pragma once\nint c;\n")
        self.commit("c")
        self.write("include/lib/a.hpp", "#pragma once\nint a;\n")   # uncommitted: not in base..HEAD
        self.assertEqual(self.run_tool("--base", "v1.0.0", "--to", "HEAD"), ["include/lib/c.hpp", "tests/c_test.cpp"])

    def test_documentation_reaches_nothing(self):
        self.write("README.md", "# lib, documented\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), "")

    def test_the_build_runs_everything(self):
        self.write("Makefile", "all:\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), "ALL")

    def test_changed_all_runs_everything(self):
        self.write("tests/fixtures/data.txt", "2\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), "ALL")

    def test_the_version_line_alone_reaches_nothing(self):
        self.write("CMakeLists.txt", "project(lib\n    VERSION 1.1.0)\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), "")
        self.write("CMakeLists.txt", "project(lib LANGUAGES CXX\n    VERSION 1.1.0)\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), "ALL")

    def test_a_registered_test_selects_only_itself(self):
        self.write("tests/CMakeLists.txt", "add(\n    a_test.cpp\n    c_test.cpp\n    e_test.cpp)\n")
        self.write("tests/e_test.cpp", "#include <lib/c.hpp>\n")
        self.assertEqual(self.run_tool("--base", "v1.0.0"), ["tests/e_test.cpp"])

    def ci(self, ref, event="push", *extra):
        return self.run_tool("--ci", *extra, env={"GITHUB_EVENT_NAME": event, "GITHUB_REF": ref,
                                                   "GITHUB_BASE_REF": ""})

    def test_ci_a_minor_tag_is_compared_with_the_previous_tag(self):
        self.write("include/lib/c.hpp", "#pragma once\nint c;\n")
        self.commit("c")
        self.git("tag", "v1.1.0")
        self.assertEqual(self.ci("refs/tags/v1.1.0"), ["include/lib/c.hpp", "tests/c_test.cpp"])

    def test_ci_full_runs(self):
        self.write("include/lib/c.hpp", "#pragma once\nint c;\n")
        self.commit("c")
        self.git("tag", "v2.0.0")
        self.assertEqual(self.ci("refs/tags/v2.0.0"), "ALL")                       # a major release
        self.assertEqual(self.ci("refs/heads/main", "schedule"), "ALL")             # nightly
        self.assertEqual(self.ci("refs/heads/main", "workflow_dispatch", "--full"), "ALL")
        self.write("include/lib/a.hpp", "#pragma once\nint a;\n")
        self.commit("a [ci full]")
        self.assertEqual(self.ci("refs/heads/main"), "ALL")


if __name__ == "__main__":
    unittest.main()

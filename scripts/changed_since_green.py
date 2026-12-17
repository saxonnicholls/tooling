#!/usr/bin/env python3
#
#  changed_since_green.py
#  snicholls-tooling
#
#  Copyright 2010-2026 Saxon Herschel Nicholls
#
#  The incremental gate's selection: what changed since the last commit CI passed, and what that reaches, so that a
#  change runs the tests, demos and benchmarks it can affect and no others (README "Incremental CI").
#
#  Prints a ';'-separated list of repository paths: every source under include_dir that changed or includes (directly
#  or not) a changed file, and every .cpp under tests_dir, demos_dir and benchmarks_dir that changed or includes one.
#  Includes resolve as the compiler resolves them: beside the including file, then under each of changed.include_path
#  (default: include_dir). Prints ALL when the change reaches beyond them (the build, scripts, the CI, third_party,
#  changed.all), and nothing for documentation (*.md).
#
#  A line_only file reaches nothing when every changed line matches its regex: the release's version line in
#  CMakeLists.txt and in vcpkg/ports/*/vcpkg.json, built in, and changed.line_only.<label> = <path> <regex> for a
#  repository's own (a test registered: the registered file is itself a change, and selected as one).
#
#  The base is, in order: --base <rev>; with --ci, from the event (below); the head of the last successful run of
#  changed.workflow (default ci.yml) on main, by gh; the latest tag. Uncommitted changes count, unless --to <rev>
#  names the other end or --ci is given.
#
#  --ci, for a workflow, reads GITHUB_EVENT_NAME, GITHUB_REF, GITHUB_BASE_REF and the head commit's message:
#    ALL    on a schedule (the nightly full run), a major release tag (vX.0.0), --full (workflow_dispatch's input),
#           or "[ci full]" in the commit message;
#    base   for a minor or patch tag, the previous tag; for a pull request, its merge base with the target branch;
#           otherwise the last green run on main.
#
#  changed_since_green.py [--root <dir>] [--config <file>] [--base <rev>] [--to <rev>] [--ci] [--full] [--explain]
#

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tooling_conf  # noqa: E402

INCLUDE = re.compile(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', re.M)
SOURCE = (".hpp", ".h", ".hh", ".hxx", ".ipp", ".inc", ".cpp", ".cc", ".cxx")
QUIET = re.compile(r"(^|/)[^/]+\.md$")
MAJOR_TAG = re.compile(r"^refs/tags/v\d+\.0\.0$")
TAG = re.compile(r"^refs/tags/v\d+\.\d+\.\d+$")
BUILT_IN_LINE_ONLY = [
    (re.compile(r"^CMakeLists\.txt$"), re.compile(r"^\s*VERSION \d+\.\d+\.\d+\s*\)?\s*$")),
    (re.compile(r"^vcpkg/ports/[^/]+/vcpkg\.json$"), re.compile(r'^\s*"version": "\d+\.\d+\.\d+",?\s*$')),
]


class Selection:
    def __init__(self, root, conf):
        self.root = root
        self.headers = [conf.get("include_dir", "include").rstrip("/")]
        self.selectable = [conf.get(k, d).rstrip("/") for k, d in
                           (("tests_dir", "tests"), ("demos_dir", "demos"), ("benchmarks_dir", "benchmarks"))]
        self.include_path = conf.list("changed.include_path") or self.headers
        self.always_all = [p.rstrip("/") for p in conf.list("changed.all")]
        self.workflow = conf.get("changed.workflow", "ci.yml")
        self.line_only = list(BUILT_IN_LINE_ONLY)
        for key, value in conf.values.items():
            if key.startswith("changed.line_only."):
                path, _, regex = value.partition(" ")
                self.line_only.append((re.compile("^" + re.escape(path) + "$"), re.compile(regex.strip())))

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True, text=True).stdout

    def under(self, path, dirs):
        return any(path == d or path.startswith(d + "/") for d in dirs)

    def last_green(self):
        try:
            out = subprocess.run(
                ["gh", "run", "list", "--workflow", self.workflow, "--branch", "main", "--status", "success",
                 "--limit", "1", "--json", "headSha"],
                cwd=self.root, check=True, capture_output=True, text=True, timeout=30).stdout
            runs = json.loads(out)
            if runs:
                sha = runs[0]["headSha"]
                self.git("cat-file", "-e", sha + "^{commit}")   # present in this clone
                return sha, "last green %s on main" % self.workflow
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            pass
        return self.git("describe", "--tags", "--abbrev=0").strip(), "latest tag (no CI result reachable)"

    def changed(self, base, to):
        span = [base, to] if to else [base]
        files = set(self.git("diff", "--name-only", *span).split())
        if not to:
            files |= set(self.git("ls-files", "--others", "--exclude-standard").split())
        for f in sorted(files):
            rule = next((line for path, line in self.line_only if path.match(f)), None)
            if rule is None:
                continue
            diff = self.git("diff", "-U0", *span, "--", f).splitlines()
            body = [d[1:] for d in diff if d[:1] in "+-" and not d.startswith(("+++", "---"))]
            if body and all(rule.match(b) for b in body):
                files.discard(f)
        return sorted(files)

    def includes(self, path, tracked):
        try:
            with open(os.path.join(self.root, path), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return set()
        found = set()
        here = posixpath.dirname(path)
        for inc in INCLUDE.findall(text):
            for base in [here, *self.include_path]:
                candidate = posixpath.normpath(posixpath.join(base, inc))
                if candidate in tracked:
                    found.add(candidate)
                    break
        return found

    def select(self, changed):
        """ALL, or the selected paths."""
        scanned = self.headers + self.selectable
        reaching = [f for f in changed
                    if not QUIET.search(f)
                    and (not self.under(f, scanned) or self.under(f, self.always_all)
                         or (self.under(f, self.selectable) and not f.endswith(SOURCE)))]
        if reaching:
            return None, reaching
        tracked = {f for f in self.git("ls-files", *scanned).split() if f.endswith(SOURCE)}
        tracked |= {f for f in changed if f.endswith(SOURCE) and self.under(f, scanned)}
        graph = {f: self.includes(f, tracked) for f in tracked}
        reached = {f for f in changed if f in tracked}
        grew = True
        while grew:
            grew = False
            for f, inc in graph.items():
                if f not in reached and inc & reached:
                    reached.add(f)
                    grew = True
        selected = sorted(f for f in reached
                          if os.path.exists(os.path.join(self.root, f))
                          and (self.under(f, self.headers)
                               or (self.under(f, self.selectable) and f.endswith((".cpp", ".cc", ".cxx")))))
        return selected, []


def ci_base(sel, args, say):
    """(base, why), or (None, why) when everything runs."""
    if args.full:
        return None, "--full"
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    ref = os.environ.get("GITHUB_REF", "")
    if event == "schedule":
        return None, "the nightly full run"
    if MAJOR_TAG.match(ref):
        return None, "a major release, " + ref[len("refs/tags/"):]
    if "[ci full]" in sel.git("log", "-1", "--format=%B", "HEAD"):
        return None, "[ci full] in the commit message"
    if TAG.match(ref):
        try:
            return sel.git("describe", "--tags", "--abbrev=0", "HEAD^").strip(), "the previous release tag"
        except subprocess.CalledProcessError:
            return None, "the first release"
    target = os.environ.get("GITHUB_BASE_REF", "")
    if event == "pull_request" and target:
        try:
            return sel.git("merge-base", "HEAD", "origin/" + target).strip(), "the merge base with " + target
        except subprocess.CalledProcessError:
            say("no merge base with origin/%s; falling back" % target)
    return sel.last_green()


def main(argv=None):
    ap = argparse.ArgumentParser(description="What changed since the last green CI, and what it reaches.")
    tooling_conf.add_arguments(ap)
    ap.add_argument("--base", help="the revision to compare with")
    ap.add_argument("--to", help="the other end (default: the working tree)")
    ap.add_argument("--ci", action="store_true", help="choose full or incremental from the GitHub event")
    ap.add_argument("--full", action="store_true", help="select everything")
    ap.add_argument("--explain", action="store_true", help="the base and the selection, to stderr")
    args = ap.parse_args(argv)
    conf = tooling_conf.load_or_exit(args, "changed_since_green")
    sel = Selection(conf.root, conf)
    say = (lambda *a: print(*a, file=sys.stderr)) if args.explain else (lambda *a: None)

    if args.base:
        base, why = args.base, "--base"
    elif args.ci:
        base, why = ci_base(sel, args, say)
    elif args.full:
        base, why = None, "--full"
    else:
        base, why = sel.last_green()
    if base is None:
        say("everything runs: " + why)
        print("ALL")
        return 0

    changed = sel.changed(base, args.to or ("HEAD" if args.ci else None))
    say("base %s (%s); %d files changed" % (base[:12], why, len(changed)))
    selected, reaching = sel.select(changed)
    if selected is None:
        say("everything runs: " + ", ".join(reaching[:8]) + (" ..." if len(reaching) > 8 else ""))
        print("ALL")
        return 0
    for f in selected:
        say("  " + f)
    say("%d paths selected" % len(selected))
    print(";".join(selected))
    return 0


if __name__ == "__main__":
    sys.exit(main())

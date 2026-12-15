#!/usr/bin/env python3
#
#  vcpkg_registry.py
#  snicholls-tooling
#
#  Copyright 2010-2026 Saxon Herschel Nicholls
#
#  A release reaches the family's vcpkg registry (STANDARDS section 2). The repository's own port
#  (vcpkg/ports/<vcpkg_port>/, proven by check.vcpkg) is copied into a registry checkout at the release tag, with the
#  SHA512 of the tag's archive in place of the portfile's "SHA512 0", and its version is added with
#  `vcpkg x-add-version`. Two commits in the registry: the port, then its version files. Nothing is pushed.
#
#      python3 third_party/tooling/scripts/vcpkg_registry.py add --registry <registry checkout> --tag vX.Y.Z
#              [--root <repository>] [--config <tooling.conf>] [--archive <file>]
#
#  The archive is the one vcpkg_from_github downloads: https://github.com/<REPO>/archive/<tag>.tar.gz, REPO from the
#  portfile. For a private repository give --archive, a file with those same bytes (fetched with the credentials that
#  clone it). The tag must exist and the port's version must be the tag's.
#
#  Exit status 0 when the registry has the port at the tag, 1 when a rule fails, 2 on a configuration error.
#

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

sys.dont_write_bytecode = True   # nothing written into a consumer's submodule checkout
import check_vcpkg  # noqa: E402
import tooling_conf  # noqa: E402

TOOL = "vcpkg_registry"


class Problem(Exception):
    pass


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        raise Problem("git %s failed: %s" % (" ".join(args), (p.stdout + p.stderr).strip()))
    return p.stdout.strip()


def sha512_of(path_or_url):
    h = hashlib.sha512()
    if os.path.exists(path_or_url):
        with open(path_or_url, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    try:
        with urllib.request.urlopen(path_or_url, timeout=120) as r:
            for chunk in iter(lambda: r.read(1 << 20), b""):
                h.update(chunk)
    except OSError as e:
        raise Problem("cannot download %s: %s" % (path_or_url, e))
    return h.hexdigest()


def fill_sha512(portfile_text, digest):
    """The portfile with its one "SHA512 0" replaced; anything else is a rule failure."""
    if len(re.findall(r"\bSHA512\s+0\b", portfile_text)) != 1:
        raise Problem("the portfile must have exactly one 'SHA512 0', for the release's archive")
    return re.sub(r"\bSHA512\s+0\b", "SHA512 " + digest, portfile_text)


def add(root, conf, registry, tag, archive):
    port = conf.require("vcpkg_port")
    ports = conf.get("vcpkg_ports", "vcpkg/ports")
    problems = check_vcpkg.static_problems(root, ports, conf.get("vcpkg_consumer", "vcpkg/consumer"), port,
                                           conf.get("cmake_project"))
    if problems:
        raise Problem("; ".join(problems))
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise tooling_conf.ConfigError("--tag %s is not vX.Y.Z" % tag)
    # the port as it is at the tag, not as the working tree has it
    manifest = json.loads(git(root, "show", "%s:%s/%s/vcpkg.json" % (tag, ports, port)))
    portfile = git(root, "show", "%s:%s/%s/portfile.cmake" % (tag, ports, port)) + "\n"
    if manifest.get("version") != tag[1:]:
        raise Problem("the port at %s is version %s, not %s" % (tag, manifest.get("version"), tag[1:]))
    m = re.search(r"\bREPO\s+([\w.-]+/[\w.-]+)", portfile)
    if not m:
        raise Problem("the portfile names no REPO <owner>/<name> for vcpkg_from_github")
    digest = sha512_of(archive or "https://github.com/%s/archive/%s.tar.gz" % (m.group(1), tag))

    if not os.path.exists(os.path.join(registry, "versions", "baseline.json")):
        raise tooling_conf.ConfigError("%s is not a registry checkout (no versions/baseline.json)" % registry)
    dest = os.path.join(registry, "ports", port)
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    for name in git(root, "ls-tree", "--name-only", tag, "%s/%s/" % (ports, port)).splitlines():
        base = os.path.basename(name)
        text = git(root, "show", "%s:%s" % (tag, name)) + "\n"
        with open(os.path.join(dest, base), "w", encoding="utf-8", newline="\n") as f:
            f.write(fill_sha512(text, digest) if base == "portfile.cmake" else text)

    git(registry, "add", os.path.join("ports", port))
    if git(registry, "status", "--porcelain", "--", os.path.join("ports", port)):
        git(registry, "commit", "-q", "-m", "%s %s: the port at %s" % (port, tag[1:], tag))
    vcpkg = os.path.join(check_vcpkg.vcpkg_root(), "vcpkg.exe" if check_vcpkg.WINDOWS else "vcpkg")
    p = subprocess.run([vcpkg, "x-add-version", port, "--x-builtin-ports-root=" + os.path.join(registry, "ports"),
                        "--x-builtin-registry-versions-dir=" + os.path.join(registry, "versions"), "--overwrite-version"],
                       cwd=registry, capture_output=True, text=True,
                       env=dict(os.environ, VCPKG_DISABLE_METRICS="1"))
    if p.returncode != 0:
        raise Problem("vcpkg x-add-version failed: %s" % (p.stdout + p.stderr).strip())
    git(registry, "add", "versions")
    if git(registry, "status", "--porcelain", "--", "versions"):
        git(registry, "commit", "-q", "-m", "%s %s: its version and the baseline" % (port, tag[1:]))
    return port


def main(argv=None):
    ap = argparse.ArgumentParser(description="Copy a release's vcpkg port into the family registry.")
    sub = ap.add_subparsers(dest="command", required=True)
    a = sub.add_parser("add", help="the port at a release tag, with its archive's SHA512, and its version")
    tooling_conf.add_arguments(a)
    a.add_argument("--registry", required=True, help="a checkout of the registry")
    a.add_argument("--tag", required=True, help="the release tag, vX.Y.Z")
    a.add_argument("--archive", help="the tag's archive as a file, for a private repository")
    args = ap.parse_args(argv)
    try:
        conf = tooling_conf.load(args.root, args.config)
        port = add(os.path.abspath(conf.root), conf, os.path.abspath(args.registry), args.tag, args.archive)
    except tooling_conf.ConfigError as e:
        print("%s: %s" % (TOOL, e))
        return 2
    except Problem as e:
        print("%s: %s" % (TOOL, e))
        return 1
    print("%s: %s %s is in the registry (two commits, not pushed)" % (TOOL, port, args.tag[1:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

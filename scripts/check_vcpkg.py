#!/usr/bin/env python3
#
#  check_vcpkg.py
#  snicholls-tooling
#
#  Copyright 2010-2026 Saxon Herschel Nicholls
#
#  The repository can be taken with vcpkg (STANDARDS section 2). The repository keeps its port in its own tree, and
#  this check installs that port, built from the working tree, with a pinned vcpkg, then builds a small consumer
#  against the installed package. A port that would fail in the family registry fails here first, in the ordinary
#  build, and so does an installed package that does not stand alone (its config must find what it needs, never
#  copy it).
#
#      python3 third_party/tooling/scripts/check_vcpkg.py --build-dir <dir> [--root <repository>]
#              [--config <tooling.conf>] [--cxx-compiler <path>] [--static-only]
#
#  Settings (tooling.conf):
#    vcpkg_port       the port's name, e.g. snicholls-core (required)
#    vcpkg_ports      the overlay ports directory, default vcpkg/ports; it holds <vcpkg_port>/vcpkg.json and
#                     <vcpkg_port>/portfile.cmake
#    vcpkg_consumer   the consumer project, default vcpkg/consumer: a vcpkg.json that depends on the port and a
#                     CMakeLists.txt that does find_package() on it. A vcpkg-configuration.json there names any
#                     registry the port's dependencies come from (the family registry; a private one for private
#                     ports).
#
#  The port's version is one more copy of the release number: it must equal project(... VERSION x.y.z) in the
#  root CMakeLists.txt (the project named cmake_project, if that is set; otherwise the first with a VERSION).
#
#  The portfile builds the working tree when it finds it three directories up (the port in this repository), and
#  otherwise the release tag, REF "v${VERSION}" (the same file, copied into the registry with the archive's SHA512).
#
#  vcpkg itself is the one version below (VCPKG_TAG), cloned once into $SNICHOLLS_CACHE_DIR (default
#  ~/.cache/snicholls) and shared by every build on the machine; $SNICHOLLS_VCPKG_ROOT names another checkout.
#  The port's and the consumer's vcpkg.json must be in vcpkg's own format (vcpkg format-manifest), which the
#  registry's x-add-version requires.
#  Each run uses its own build, package and install trees under --build-dir and no binary cache, since vcpkg
#  hashes the port and not the working tree it builds.
#
#  Exit status 0 when the consumer builds, 1 when a rule or the build fails, 2 on a configuration error.
#

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True   # nothing written into a consumer's submodule checkout
import tooling_conf  # noqa: E402

TOOL = "check_vcpkg"
VCPKG_TAG = "2026.10.16"
VCPKG_URL = "https://github.com/microsoft/vcpkg.git"
WINDOWS = os.name == "nt"


class Problem(Exception):
    pass


def cmake_version(root, project):
    path = os.path.join(root, "CMakeLists.txt")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read()
    name = re.escape(project) if project else r"[A-Za-z0-9_.+-]+"
    m = re.search(r"\bproject\s*\(\s*%s\b[^)]*?\bVERSION\s+(\d+\.\d+\.\d+)" % name, text, re.I)
    return m.group(1) if m else None


def static_problems(root, ports, consumer, port, project=None):
    """The rules that need no build: the port and the consumer are where the settings say, and agree."""
    problems = []
    port_dir = os.path.join(root, ports, port)
    manifest = os.path.join(port_dir, "vcpkg.json")
    portfile = os.path.join(port_dir, "portfile.cmake")
    for path in (manifest, portfile):
        if not os.path.exists(path):
            problems.append("%s does not exist" % os.path.relpath(path, root))
    if os.path.exists(manifest):
        try:
            with open(manifest, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("name") != port:
                problems.append("%s: name is %r, not %r (vcpkg_port)" % (os.path.relpath(manifest, root),
                                                                       data.get("name"), port))
            if "version" not in data:
                problems.append("%s: no \"version\" (vcpkg_port's versioning is \"version\": \"X.Y.Z\")"
                                % os.path.relpath(manifest, root))
            else:
                release = cmake_version(root, project)
                if release is None:
                    problems.append("CMakeLists.txt: no project(... VERSION x.y.z) to compare the port's version with")
                elif data["version"] != release:
                    problems.append("%s: version %s, but CMakeLists.txt's project is %s"
                                    % (os.path.relpath(manifest, root), data["version"], release))
        except json.JSONDecodeError as e:
            problems.append("%s: not JSON: %s" % (os.path.relpath(manifest, root), e))
    if os.path.exists(portfile):
        with open(portfile, encoding="utf-8") as f:
            text = f.read()
        if 'REF "v${VERSION}"' not in text:
            problems.append('%s: the release is fetched by its tag, REF "v${VERSION}", so the registry\'s copy '
                            'builds the release it names' % os.path.relpath(portfile, root))
    consumer_manifest = os.path.join(root, consumer, "vcpkg.json")
    if not os.path.exists(os.path.join(root, consumer, "CMakeLists.txt")):
        problems.append("%s does not exist" % os.path.join(consumer, "CMakeLists.txt"))
    if not os.path.exists(consumer_manifest):
        problems.append("%s does not exist" % os.path.join(consumer, "vcpkg.json"))
    else:
        try:
            with open(consumer_manifest, encoding="utf-8") as f:
                deps = json.load(f).get("dependencies", [])
            names = [d if isinstance(d, str) else d.get("name") for d in deps]
            if port not in names:
                problems.append("%s: does not depend on %s" % (os.path.join(consumer, "vcpkg.json"), port))
        except json.JSONDecodeError as e:
            problems.append("%s: not JSON: %s" % (os.path.join(consumer, "vcpkg.json"), e))
    return problems


def run(cmd, **kwargs):
    p = subprocess.run(cmd, capture_output=True, text=True, **kwargs)
    if p.returncode != 0:
        tail = (p.stdout + p.stderr).strip().splitlines()[-40:]
        raise Problem("%s failed (exit %d):\n  %s" % (" ".join(cmd[:3]), p.returncode, "\n  ".join(tail)))
    return p


def vcpkg_root():
    """The pinned vcpkg, cloned and bootstrapped once per machine; concurrent first runs each build their own and
    one rename wins."""
    given = os.environ.get("SNICHOLLS_VCPKG_ROOT")
    if given:
        if not os.path.exists(os.path.join(given, "scripts", "buildsystems", "vcpkg.cmake")):
            raise tooling_conf.ConfigError("SNICHOLLS_VCPKG_ROOT=%s is not a vcpkg checkout" % given)
        return given
    cache = os.environ.get("SNICHOLLS_CACHE_DIR") or os.path.join(
        os.environ.get("LOCALAPPDATA") if WINDOWS and os.environ.get("LOCALAPPDATA") else
        os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "snicholls")
    root = os.path.join(cache, "vcpkg-" + VCPKG_TAG)
    tool = os.path.join(root, "vcpkg.exe" if WINDOWS else "vcpkg")
    if os.path.exists(tool):
        return root
    os.makedirs(cache, exist_ok=True)
    staging = "%s.staging-%d" % (root, os.getpid())
    shutil.rmtree(staging, ignore_errors=True)
    try:
        run(["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1", "--branch", VCPKG_TAG,
             VCPKG_URL, staging])
        bootstrap = [os.path.join(staging, "bootstrap-vcpkg.bat")] if WINDOWS else \
            ["sh", os.path.join(staging, "bootstrap-vcpkg.sh")]
        run(bootstrap + ["-disableMetrics"], cwd=staging)
        try:
            os.rename(staging, root)
        except OSError:
            if not os.path.exists(tool):   # another run won the rename only if its tool is there
                raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return root


def unformatted(vcpkg, work, root, manifests):
    """The manifests vcpkg would rewrite: a registry's x-add-version refuses them, so a release would fail."""
    found = []
    tool = os.path.join(vcpkg, "vcpkg.exe" if WINDOWS else "vcpkg")
    for rel in manifests:
        copy = os.path.join(work, "format", rel.replace("/", "_"))
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        shutil.copyfile(os.path.join(root, rel), copy)
        run([tool, "format-manifest", copy], env=dict(os.environ, VCPKG_DISABLE_METRICS="1"))
        with open(os.path.join(root, rel), encoding="utf-8") as a, open(copy, encoding="utf-8") as b:
            if a.read().replace("\r\n", "\n") != b.read().replace("\r\n", "\n"):
                found.append(rel)
    return found


def build_consumer(root, ports, consumer, build_dir, cxx_compiler, port):
    vcpkg = vcpkg_root()
    work = os.path.join(os.path.abspath(build_dir), "check_vcpkg")
    shutil.rmtree(work, ignore_errors=True)   # vcpkg_installed would otherwise be taken as current
    os.makedirs(work)
    bad = unformatted(vcpkg, work, root, ["%s/%s/vcpkg.json" % (ports, port), "%s/vcpkg.json" % consumer])
    if bad:
        raise Problem("not in vcpkg's format (the registry refuses it): %s; run vcpkg format-manifest on each"
                      % ", ".join(bad))
    options = ["--binarysource=clear",
               "--x-buildtrees-root=" + os.path.join(work, "buildtrees"),
               "--x-packages-root=" + os.path.join(work, "packages")]
    configure = ["cmake", "-S", os.path.join(root, consumer), "-B", os.path.join(work, "consumer"),
                 "-DCMAKE_TOOLCHAIN_FILE=" + os.path.join(vcpkg, "scripts", "buildsystems", "vcpkg.cmake"),
                 "-DVCPKG_OVERLAY_PORTS=" + os.path.join(root, ports),
                 "-DVCPKG_INSTALL_OPTIONS=" + ";".join(options),
                 "-DCMAKE_BUILD_TYPE=Release"]
    if cxx_compiler:
        configure.append("-DCMAKE_CXX_COMPILER=" + cxx_compiler)
    env = dict(os.environ, VCPKG_DISABLE_METRICS="1")
    run(configure, env=env)
    run(["cmake", "--build", os.path.join(work, "consumer"), "--config", "Release"], env=env)


def main(argv=None):
    ap = argparse.ArgumentParser(description="The repository's vcpkg port installs and a consumer builds on it.")
    tooling_conf.add_arguments(ap)
    ap.add_argument("--build-dir", help="where the check builds (required unless --static-only)")
    ap.add_argument("--cxx-compiler", help="the C++ compiler for the port and the consumer")
    ap.add_argument("--static-only", action="store_true", help="check the files only; fetch and build nothing")
    args = ap.parse_args(argv)
    try:
        conf = tooling_conf.load(args.root, args.config)
        port = conf.require("vcpkg_port")
        ports = conf.get("vcpkg_ports", "vcpkg/ports")
        consumer = conf.get("vcpkg_consumer", "vcpkg/consumer")
        if not args.static_only and not args.build_dir:
            raise tooling_conf.ConfigError("--build-dir is required unless --static-only")
        root = os.path.abspath(conf.root)
        problems = static_problems(root, ports, consumer, port, conf.get("cmake_project"))
        if problems:
            for p in problems:
                print("%s: %s" % (TOOL, p))
            return 1
        if not args.static_only:
            build_consumer(root, ports, consumer, args.build_dir, args.cxx_compiler, port)
    except tooling_conf.ConfigError as e:
        print("%s: %s" % (TOOL, e))
        return 2
    except Problem as e:
        print("%s: %s" % (TOOL, e))
        return 1
    print("%s: %s installs with vcpkg %s and the consumer builds on it" % (TOOL, port, VCPKG_TAG)
          if not args.static_only else "%s: %s's port and consumer are in place" % (TOOL, port))
    return 0


if __name__ == "__main__":
    sys.exit(main())

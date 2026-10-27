#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Signs an apk built elsewhere (the GitHub workflow) with the release key, which
never leaves this PC, and writes the matching updates-android.json.

    python tools/sign_apk.py [apk, or folder that has it]

It asks for the folder of the keys (or the keystore itself): paste it and press
enter. It also asks for the apk if it isn't given.

The result goes into a "signed" folder next to the apk. The password is read
from the properties file of rapt, so it isn't written here or on the command
line.
"""

import argparse
import collections
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(REPO))), "SDK", "Renpy 6.99.12.4")

# The keystore that signs the apk (bundle.keystore is only for app bundles)
KEYSTORE_NAME = "android.keystore"
PROPERTIES = os.path.join(SDK, "rapt", "project", "local.properties")

# SHA-256 of the certificate of the published apk (public). An apk signed with
# another key can't be installed over the one the players have
CERTIFICATE = "d30a2fea8b51cc270ac674b66b45af8b4309f8966789c0df20365748e4bfbb5b"


def fail(message):
    sys.exit("[ERROR] " + message)


def find_apk(path):
    if os.path.isfile(path):
        return os.path.abspath(path)

    found = glob.glob(os.path.join(glob.escape(path), "*.apk"))

    if len(found) != 1:
        fail("Expected one apk in %s, found %d" % (path, len(found)))

    return os.path.abspath(found[0])


def ask_path(question):
    try:
        # "Copy as path" of Windows wraps it in quotes
        answer = input(question).strip().strip("\"'").strip()
    except (EOFError, KeyboardInterrupt):
        fail("Cancelled")

    if not answer:
        fail("No path given")

    return answer


def find_keystore(path):
    if os.path.isdir(path):
        path = os.path.join(path, KEYSTORE_NAME)

    if not os.path.isfile(path):
        fail("Missing " + path)

    return os.path.abspath(path)


def find_build_tools():
    found = glob.glob(os.path.join(glob.escape(SDK), "rapt", "Sdk", "build-tools", "*"))

    if not found:
        fail("No Android build-tools in " + SDK)

    return max(found, key=lambda p: [int(n) for n in re.findall(r"\d+", os.path.basename(p))])


def read_properties(path):
    rv = {}

    with open(path, encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                key, value = line.rstrip("\r\n").split("=", 1)
                rv[key.strip()] = value.strip()

    return rv


def run(command, env=None):
    result = subprocess.run(command, env=env, capture_output=True, text=True, errors="replace")

    if result.returncode:
        fail("%s failed:\n%s%s" % (os.path.basename(command[0]), result.stdout, result.stderr))

    return result.stdout


def main():
    parser = argparse.ArgumentParser(description="Sign an apk with the release key.")
    parser.add_argument("apk", nargs="?", help="The apk, or the folder that contains it.")
    parser.add_argument("--keys", help="The folder of the keys, or the keystore. Asked if not given.")
    parser.add_argument("--properties", default=PROPERTIES, help="File with key.alias and the passwords.")
    parser.add_argument("--certificate", default=CERTIFICATE, help="Expected SHA-256 of the certificate.")
    args = parser.parse_args()

    apk = find_apk(args.apk or ask_path("Path of the apk (or its folder): "))
    keystore = find_keystore(args.keys or ask_path("Path of the keys: "))

    if not os.path.isfile(args.properties):
        fail("Missing " + args.properties)

    tools = find_build_tools()
    java = os.path.join(os.environ["JAVA_HOME"], "bin", "java") if "JAVA_HOME" in os.environ else "java"
    apksigner = [java, "-jar", os.path.join(tools, "lib", "apksigner.jar")]

    properties = read_properties(args.properties)
    env = dict(os.environ)

    try:
        alias = properties["key.alias"]
        env["SIGN_STORE_PASSWORD"] = properties["key.store.password"]
        env["SIGN_KEY_PASSWORD"] = properties["key.alias.password"]
    except KeyError as e:
        fail("%s has no %s" % (args.properties, e))

    folder = os.path.join(os.path.dirname(apk), "signed")
    os.makedirs(folder, exist_ok=True)
    signed = os.path.join(folder, os.path.basename(apk))

    run(apksigner + [
        "sign",
        "--ks", keystore,
        "--ks-key-alias", alias,
        "--ks-pass", "env:SIGN_STORE_PASSWORD",
        "--key-pass", "env:SIGN_KEY_PASSWORD",
        "--v4-signing-enabled", "false",
        "--out", signed,
        apk,
    ], env=env)

    output = run(apksigner + ["verify", "--print-certs", signed])
    digests = re.findall(r"certificate SHA-256 digest: ([0-9a-f]{64})", output)

    if set(digests) != {args.certificate.lower()}:
        os.remove(signed)
        fail("Signed with an unexpected certificate: %s" % (", ".join(digests) or "none"))

    run([os.path.join(tools, "zipalign"), "-c", "4", signed])

    badging = run([os.path.join(tools, "aapt"), "dump", "badging", signed])
    package = re.search(r"^package: .*?versionCode='(\d+)' versionName='([^']*)'", badging, re.M)

    if not package:
        fail("Couldn't read the version of the apk")

    sha256 = hashlib.sha256()

    with open(signed, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha256.update(block)

    # Same fields as write_update_info of rapt
    info = collections.OrderedDict([
        ("version", package.group(2)),
        ("version_code", int(package.group(1))),
        ("file", os.path.basename(signed)),
        ("size", os.path.getsize(signed)),
        ("sha256", sha256.hexdigest()),
    ])

    with open(os.path.join(folder, "updates-android.json"), "w", newline="\n") as f:
        json.dump(info, f, indent=4)
        f.write("\n")

    print("[OK] " + signed)
    print("     version %s (%s), %d bytes" % (info["version"], info["version_code"], info["size"]))


if __name__ == "__main__":
    main()

"""Fictional protocol/limit fixture; no production engine behavior."""
import json
import os
import resource
import sys
import time


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
    if mode == "crash":
        print("fixture diagnostic", file=sys.stderr)
        sys.exit(7)
    if mode == "alloc":  # grow resident memory in steps until the sidecar limit kills us
        held = []
        while True:
            held.append(bytearray(b"\1") * (32 * 1024 * 1024))
            time.sleep(0.03)
    if mode == "timeout":
        time.sleep(10)
    if mode == "invalid":
        print("invalid json")
        return
    if mode == "nonfinite":
        print('{"value":NaN}')
        return
    print(json.dumps({"ok": True, "memory_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
                      "enforcement": os.environ.get("OTP_READING_MEMORY_ENFORCEMENT")}))


if __name__ == "__main__":
    main()

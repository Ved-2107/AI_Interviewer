#!/usr/bin/env python3
"""Standard input/output adapter for Docker and --cmd mode."""

import sys
import json
import traceback
from interviewer.core import InterviewerSystem


METHODS = ("start", "suggest", "asked", "record", "notes", "report", "rank")


def main():
    copilot = InterviewerSystem()
    
    for raw in sys.stdin.buffer:
        if not raw.strip():
            continue
        try:
            request = json.loads(raw.decode("utf-8"))
            method = request["method"]
            params = request.get("params", {})
            
            if method not in METHODS:
                raise ValueError(f"Unknown method: {method}")
            
            result = getattr(copilot, method)(**params)
            reply = {"result": {} if result is None else result}
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            reply = {"error": {"message": f"{type(exc).__name__}: {exc}"}}
        
        # Write JSON reply to stdout (ASCII only)
        sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=True).encode("ascii") + b"\n")
        sys.stdout.buffer.flush()
    
    # Cleanup
    copilot.cleanup()


if __name__ == "__main__":
    main()
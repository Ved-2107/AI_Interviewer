#!/usr/bin/env bash
# Environment setup for ai-interviewer project
# Source this file: source scripts/env.sh

# Detect STARTER_KIT_DIR
if [[ -n "${STARTER_KIT_DIR:-}" ]]; then
    : # already set
elif [[ -d "${PWD}/harness" && -d "${PWD}/candidates" ]]; then
    export STARTER_KIT_DIR="${PWD}"
elif [[ -d "${HOME}/starter-kit/harness" && -d "${HOME}/starter-kit/candidates" ]]; then
    export STARTER_KIT_DIR="${HOME}/starter-kit"
elif [[ -d "/content/starter-kit/harness" && -d "/content/starter-kit/candidates" ]]; then
    export STARTER_KIT_DIR="/content/starter-kit"
elif [[ -d "/kaggle/input" ]]; then
    # Try to find it under /kaggle/input
    FOUND=$(find /kaggle/input -maxdepth 3 -type d -name "harness" 2>/dev/null | head -1)
    if [[ -n "${FOUND}" && -d "${FOUND}/../candidates" ]]; then
        export STARTER_KIT_DIR="${FOUND}/.."
    fi
else
    echo "ERROR: STARTER_KIT_DIR not found. Set it manually or ensure starter kit is in one of the standard locations." >&2
    return 1
fi

# Detect PROJECT_DIR (this script's directory parent)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PROJECT_DIR="$(dirname "${SCRIPT_DIR}")"

# Validate both paths
if [[ ! -d "${STARTER_KIT_DIR}/harness" || ! -d "${STARTER_KIT_DIR}/candidates" ]]; then
    echo "ERROR: STARTER_KIT_DIR (${STARTER_KIT_DIR}) does not contain harness/ and candidates/" >&2
    return 1
fi

if [[ ! -d "${PROJECT_DIR}/interviewer" ]]; then
    echo "ERROR: PROJECT_DIR (${PROJECT_DIR}) does not contain interviewer/ package" >&2
    return 1
fi

echo "STARTER_KIT_DIR=${STARTER_KIT_DIR}"
echo "PROJECT_DIR=${PROJECT_DIR}"
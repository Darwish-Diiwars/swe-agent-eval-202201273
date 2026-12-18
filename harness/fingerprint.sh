#!/usr/bin/env bash
# Prints the environment fingerprint required by the README (paste the output into README.md).
echo "## Environment fingerprint ($(date -u +%FT%TZ))"
echo "- Host: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | xargs), $(nproc) threads, $(free -h | awk '/Mem:/{print $2}') RAM visible to WSL2"
echo "- GPU: none used (Intel Iris Xe, no CUDA/ROCm) - CPU-only inference"
echo "- OS: $(. /etc/os-release; echo $PRETTY_NAME), kernel $(uname -r) (WSL2 on Windows 10 build 19045.6456)"
echo "- Docker: $(docker --version 2>/dev/null || echo 'not installed in WSL (containers not used for the reported runs)')"
echo "- Python: $(python --version 2>&1)"
echo "- OpenHands: openhands-ai $(uv pip show openhands-ai 2>/dev/null | awk '/^Version/{print $2}'), openhands-sdk $(uv pip show openhands-sdk 2>/dev/null | awk '/^Version/{print $2}')"
echo "- Ollama: $(ollama --version 2>&1 | tail -1)"
echo '- Models (ollama list):'; ollama list | sed 's/^/    /'
echo '- Base model digest (ollama show --modelfile qwen2.5-coder:7b):'
ollama show --modelfile qwen2.5-coder:7b | grep -E '^FROM' | sed 's/^/    /'

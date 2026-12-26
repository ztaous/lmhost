#!/usr/bin/env bash
# Run a llama-bench profile on one llama.cpp build and save the results.
# Usage: benchmarks/scripts/llama-bench.sh hip|vulkan <model.gguf> [matrix|depth] [extra llama-bench args...]
# llama-bench: $LLAMA_BENCH, else the current llama.cpp build of lmhost (HIP); hip|vulkan labels the results.
#   matrix: pp512, pp4096, tg128 x flash attention on/off x ubatch 512/1024/2048, per KV cache type
#   depth:  pp512 and tg128 at context depth 0 and 8192, per KV cache type, flash attention on
#   llama-bench appends repeated options to its test list, so extra args must not repeat
#   options the profile sets (-ngl -r -ctk -ctv -fa -p -n -d -b -ub).
# Results: benchmarks/results/<date>-<hhmmss>-<backend>-<model>-<profile>.{jsonl,md}
set -euo pipefail
backend=${1:?usage: $0 hip|vulkan <model.gguf> [matrix|depth] [args...]}
model=${2:?model path required}
profile=${3:-matrix}
shift $(( $# < 3 ? $# : 3 ))
[[ $backend == hip || $backend == vulkan ]] || { echo "backend must be hip or vulkan" >&2; exit 2; }
[[ $backend == hip || -n ${LLAMA_BENCH:-} ]] || { echo "vulkan needs LLAMA_BENCH: lmhost builds only HIP" >&2; exit 2; }
bin=${LLAMA_BENCH:-${XDG_DATA_HOME:-$HOME/.local/share}/lmhost/builds/llama/current/bin/llama-bench}
bin=$(realpath -m "$bin")
[[ -x $bin ]] || { echo "missing $bin; run lmhost engine install llama, or set LLAMA_BENCH" >&2; exit 1; }
[[ -f $model ]] || { echo "missing model: $model" >&2; exit 1; }
[[ $backend == hip ]] && export HSA_OVERRIDE_GFX_VERSION=10.3.0

case $profile in
  matrix) args=(-p "512,4096" -n 128 -b 2048 -ub "512,1024,2048"); fa_modes=on,off ;;
  depth)  args=(-p 512 -n 128 -d "0,8192" -b 2048 -ub 512); fa_modes=on ;;
  *) echo "unknown profile: $profile" >&2; exit 2 ;;
esac

out=$(realpath "$(dirname "$0")/../results")/$(date +%F-%H%M%S)-$backend-$(basename "$model" .gguf)-$profile
cd "$(dirname "$model")"  # llama-bench records the -m path; give it the file name only
model=$(basename "$model")
failed=()
for kv in f16 q8_0; do
  fa=$fa_modes
  [[ $kv != f16 ]] && fa=on  # a quantized V cache needs flash attention
  "$bin" -m "$model" -ngl 99 -r 3 -ctk "$kv" -ctv "$kv" -fa "$fa" "${args[@]}" "$@" \
    -o jsonl -oe md >> "$out.jsonl" 2>> "$out.md" || failed+=("$kv")
done
echo "saved $out.{jsonl,md}"
if (( ${#failed[@]} )); then
  echo "llama-bench failed for KV cache type: ${failed[*]} (see $out.md)" >&2
  exit 1
fi

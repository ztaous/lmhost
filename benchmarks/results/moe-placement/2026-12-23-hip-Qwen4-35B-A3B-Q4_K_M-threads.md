# Thread count, Qwen4-35B-A3B, ROCm

Run on 2026-12-23 between 01:00 and 01:14 with the `hip` build (b13597, commit cbaade7). The table is copied from the command's standard output.

Command: `HSA_OVERRIDE_GFX_VERSION=10.3.0 llama-bench -m Qwen4-35B-A3B-Q4_K_M.gguf -ngl 99 -fa on -b 2048 -ub 2048 -ncmoe 36 -p 2048 -n 128 -r 3 -t 4,5,6,8,12 -o md`

| model                          |       size |     params | backend    | ngl |  n_cpu_moe | threads | n_ubatch |  fa |            test |                  t/s |
| ------------------------------ | ---------: | ---------: | ---------- | --: | ---------: | ------: | -------: | --: | --------------: | -------------------: |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       4 |     2048 |   1 |          pp2048 |       544.47 ± 21.42 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       4 |     2048 |   1 |           tg128 |         26.98 ± 0.07 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       5 |     2048 |   1 |          pp2048 |        550.04 ± 9.35 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       5 |     2048 |   1 |           tg128 |         26.70 ± 0.36 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       6 |     2048 |   1 |          pp2048 |        528.55 ± 3.72 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       6 |     2048 |   1 |           tg128 |         26.94 ± 0.01 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       8 |     2048 |   1 |          pp2048 |        534.65 ± 4.29 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |       8 |     2048 |   1 |           tg128 |         26.78 ± 0.18 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |      12 |     2048 |   1 |          pp2048 |        531.59 ± 9.42 |
| qwen4exp 35B.A3B Q4_K - Medium |  33.59 GiB |    56.38 B | ROCm       |  99 |         36 |      12 |     2048 |   1 |           tg128 |         21.02 ± 0.86 |

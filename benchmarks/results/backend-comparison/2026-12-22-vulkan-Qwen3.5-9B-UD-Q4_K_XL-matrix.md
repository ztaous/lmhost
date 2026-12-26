ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon RX 6600 XT (RADV NAVI23) (radv) | uma: 0 | rebar: 0 | fp16: dot2 | bf16: 0 | fp8: 0 | fp4: 0 | warp size: 32 | shared memory: 65536 | int dot: 1 | matrix cores: none
ggml_vulkan: codegen: on (shaderc)
| model                          |       size |     params | backend    | ngl | n_ubatch |  fa |            test |                  t/s |
| ------------------------------ | ---------: | ---------: | ---------- | --: | -------: | --: | --------------: | -------------------: |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   1 |           pp512 |        721.97 ± 1.50 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   1 |          pp4096 |        705.26 ± 1.50 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   1 |           tg128 |         40.75 ± 0.10 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   0 |           pp512 |        729.93 ± 0.65 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   0 |          pp4096 |        717.08 ± 0.41 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   0 |           tg128 |         40.89 ± 0.09 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   1 |           pp512 |        733.62 ± 1.23 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   1 |          pp4096 |        724.92 ± 0.38 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   1 |           tg128 |         40.99 ± 0.06 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   0 |           pp512 |        727.69 ± 3.62 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   0 |          pp4096 |        720.87 ± 0.44 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   0 |           tg128 |         40.88 ± 0.14 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   1 |           pp512 |        732.71 ± 1.71 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   1 |          pp4096 |        722.40 ± 0.86 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   1 |           tg128 |         41.01 ± 0.04 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   0 |           pp512 |        731.94 ± 0.39 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   0 |          pp4096 |        712.46 ± 0.77 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   0 |           tg128 |         40.74 ± 0.06 |

build: cbaade7 (1)
ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon RX 6600 XT (RADV NAVI23) (radv) | uma: 0 | rebar: 0 | fp16: dot2 | bf16: 0 | fp8: 0 | fp4: 0 | warp size: 32 | shared memory: 65536 | int dot: 1 | matrix cores: none
ggml_vulkan: codegen: on (shaderc)
| model                          |       size |     params | backend    | ngl | n_ubatch | type_k | type_v |  fa |            test |                  t/s |
| ------------------------------ | ---------: | ---------: | ---------- | --: | -------: | -----: | -----: | --: | --------------: | -------------------: |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   q8_0 |   q8_0 |   1 |           pp512 |       723.19 ± 11.29 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   q8_0 |   q8_0 |   1 |          pp4096 |        700.89 ± 0.62 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |      512 |   q8_0 |   q8_0 |   1 |           tg128 |         39.56 ± 0.03 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   q8_0 |   q8_0 |   1 |           pp512 |        715.82 ± 0.90 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   q8_0 |   q8_0 |   1 |          pp4096 |        718.13 ± 9.98 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     1024 |   q8_0 |   q8_0 |   1 |           tg128 |         40.88 ± 0.03 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   q8_0 |   q8_0 |   1 |           pp512 |        733.55 ± 0.71 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   q8_0 |   q8_0 |   1 |          pp4096 |        719.83 ± 1.28 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |     2048 |   q8_0 |   q8_0 |   1 |           tg128 |         40.89 ± 0.01 |

build: cbaade7 (1)

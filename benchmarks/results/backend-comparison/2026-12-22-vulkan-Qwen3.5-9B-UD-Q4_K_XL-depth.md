ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon RX 6600 XT (RADV NAVI23) (radv) | uma: 0 | rebar: 0 | fp16: dot2 | bf16: 0 | fp8: 0 | fp4: 0 | warp size: 32 | shared memory: 65536 | int dot: 1 | matrix cores: none
ggml_vulkan: codegen: on (shaderc)
| model                          |       size |     params | backend    | ngl |  fa |            test |                  t/s |
| ------------------------------ | ---------: | ---------: | ---------- | --: | --: | --------------: | -------------------: |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   1 |           pp512 |        732.86 ± 1.73 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   1 |           tg128 |         40.89 ± 0.15 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   1 |   pp512 @ d8192 |        643.06 ± 3.04 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   1 |   tg128 @ d8192 |         38.93 ± 0.07 |

build: cbaade7 (1)
ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon RX 6600 XT (RADV NAVI23) (radv) | uma: 0 | rebar: 0 | fp16: dot2 | bf16: 0 | fp8: 0 | fp4: 0 | warp size: 32 | shared memory: 65536 | int dot: 1 | matrix cores: none
ggml_vulkan: codegen: on (shaderc)
| model                          |       size |     params | backend    | ngl | type_k | type_v |  fa |            test |                  t/s |
| ------------------------------ | ---------: | ---------: | ---------- | --: | -----: | -----: | --: | --------------: | -------------------: |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   q8_0 |   q8_0 |   1 |           pp512 |        730.76 ± 4.06 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   q8_0 |   q8_0 |   1 |           tg128 |         40.74 ± 0.13 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   q8_0 |   q8_0 |   1 |   pp512 @ d8192 |        645.49 ± 5.72 |
| qwen35 9B Q4_K - Medium        |   5.55 GiB |     8.95 B | Vulkan     |  99 |   q8_0 |   q8_0 |   1 |   tg128 @ d8192 |         39.45 ± 0.08 |

build: cbaade7 (1)

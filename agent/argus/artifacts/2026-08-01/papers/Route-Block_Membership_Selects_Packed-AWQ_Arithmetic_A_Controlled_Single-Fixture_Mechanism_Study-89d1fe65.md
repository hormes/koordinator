# Route-Block Membership Selects Packed-AWQ Arithmetic: A Controlled Single-Fixture Mechanism Study

- 来源: arXiv cs.DC
- 链接: <http://arxiv.org/abs/2607.26316v1>
- PDF: <https://arxiv.org/pdf/2607.26316v1>
- 作者: Lukas Stepanek
- 分类: GPU/Kernel Optimization  ·  score 8/10

## 摘要

Mixture-of-experts (MoE) inference first aligns routed tokens into padded expert blocks, then executes packed quantized matrix multiplication over those blocks. This preprocessing is often treated as bookkeeping. In one pre-specified Qwen3-Coder AWQ layer-6 fixture on a pinned vLLM/Marlin build and RTX 3090 runtime, we show that the tested route-block interventions select exact packed arithmetic trajectories. Two fixed preconstruction histories produced distinct native alignments and exact trajectories. Injecting the opposite alignment transferred W13, activation, routed-W2, and final outputs. Permuting two routes within one block preserved each native trajectory, while exchanging two prior-data-selected routes across the boundary between expert-106 blocks 40 and 41 transferred the complete opposite trajectory. Source- and binary-derived schedule geometry maps those blocks to direct/full-K and split/global-reduction classes. Forcing a single-slice 200-block grid made W13 bitwise equal. Stable canonical construction made both histories converge to a third exact trajectory. The confirmatory cohort contains 70 valid cold processes and seven required perturbation rejections. This is a causal mechanism result for one fixture, not a prevalence, allocator, portability, or serving-impact claim.

## LLM 分析

> MoE inference performance is highly sensitive to the alignment of routed tokens into packed expert blocks, where specific routing permutations directly dictate the bitwise output of quantized matrix multiplication kernels.

**关键创新**:
- Identification of deterministic bitwise trajectory dependence on token-to-expert block alignment
- Demonstration of cross-boundary route exchange effects on quantized GEMM output
- Classification of block schedule geometry into direct/full-K and split/global-reduction classes
- Validation of single-slice grid forcing as a method to achieve bitwise consistency in W13 operations

**Infra 影响**: This research highlights potential non-determinism in MoE inference kernels, suggesting that scheduling and packing strategies must be strictly controlled to ensure bitwise reproducibility in distributed or quantized environments.

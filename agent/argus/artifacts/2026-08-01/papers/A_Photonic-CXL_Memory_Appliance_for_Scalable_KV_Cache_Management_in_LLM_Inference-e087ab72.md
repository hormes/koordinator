# A Photonic-CXL Memory Appliance for Scalable KV Cache Management in LLM Inference

- 来源: arXiv cs.PF
- 链接: <http://arxiv.org/abs/2607.27187v1>
- PDF: <https://arxiv.org/pdf/2607.27187v1>
- 作者: Jing Ding, Yash Nishant, Chandrish Ambati, Jyothsna Kamati, Trung Diep
- 分类: Storage/Memory  ·  score 9/10

## 摘要

LLM inference at scale faces a memory wall. The KV cache demands tens of terabytes at hundreds of gigabytes per second, yet no current memory tier delivers both at once. Characterization across multi-generation GPU systems with various LLaMA models shows host memory retrieval achieves up to 100x speedup over re-computation but supports only tens of concurrent long-context users. Electrical CXL pooling theoretically bridges this gap, but switch latency, cable reach limits, and power-scaling issues prevent practical TB-scale deployments. We present the Marvell Photonic Fabric Memory Appliance, a photonic-CXL hybrid architecture replacing electrical switches with a passive fiber shuffle to deliver 32 TB shared memory across 16 hosts via a switch-free full- crossbar topology. Emulation results demonstrate over 50 percent latency reduction versus electrical CXL pools. Simulation results show that the PF Memory Appliance eliminates cache eviction cliffs by improving time-to-first-token by 6.6x for multi-turn conversations workloads.

## LLM 分析

> A photonic-CXL hybrid architecture replaces electrical switches with a passive fiber shuffle to enable low-latency, TB-scale shared memory for KV cache offloading.

**关键创新**:
- Switch-free full-crossbar topology using passive fiber shuffles
- Photonic-CXL hybrid architecture for memory disaggregation
- 32 TB shared memory capacity across 16 hosts
- Elimination of cache eviction cliffs in long-context LLM workloads

**Infra 影响**: Significantly improves inference scalability by enabling massive KV cache offloading without the latency penalties of traditional electrical CXL switches, reducing time-to-first-token by 6.6x.

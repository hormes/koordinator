# DualDecoder: Accelerate Long Context LLM Inference by Predictive Prefetch

- 来源: arXiv cs.DC
- 链接: <http://arxiv.org/abs/2607.26475v1>
- PDF: <https://arxiv.org/pdf/2607.26475v1>
- 作者: Zuning Liang, Zhiyi Yao, Qi Chen, Yuedong Xu, Hao Dai, Zhiqiang Ding, Tongkai Yang, Jinlong Hou, Yuan Cheng
- 分类: Inference/Serving  ·  score 9/10

## 摘要

Long-context inference is becoming a fundamental capability for modern LLM serving, especially driven by emerging agentic applications. Yet it faces a severe memory wall that the KV cache scales proportionally with increasing context length and request concurrency. Existing sparse KV cache methods offload most KV entries to host memory and retrieve only the critical KV entries needed by each decoding step. However, they commonly introduce substantial auxiliary states in GPU memory for KV retrieval management. Our measurements show that these often-overlooked auxiliary states introduce significant memory overhead and become a new bottleneck under high-concurrency workloads. In this paper, we present DualDecoder, a lightweight serving system for long-context LLM inference that enables efficient sparse KV cache retrieval from host memory. Our key insight is that the critical KV entries required for decoding the next token can be accurately predicted from the preceding speculated token. This predictability enables KV retrieval to be proactively prefetched and overlapped with decoding computation, effectively eliminating the GPU memory overhead of auxiliary states. To achieve this prefetching efficiently, DualDecoder leverages a novel dual-token decoding pipeline that accurately identifies critical KV entries with negligible computational overhead, and designs a layer-aware transfer schedule to overlap KV prefetching with model computation and a layer-scoped memory manager to reduce the GPU runtime buffer. Experimental results show that DualDecoder improves decoding throughput by up to 2.62$\times$ over state-of-the-art systems while preserving decoding latency and model quality.

## LLM 分析

> DualDecoder eliminates auxiliary state overhead in sparse KV cache systems by using a dual-token decoding pipeline to proactively prefetch critical KV entries from host memory.

**关键创新**:
- Dual-token decoding pipeline for predicting and prefetching critical KV entries
- Layer-aware transfer scheduling to overlap host-to-GPU KV retrieval with model computation
- Layer-scoped memory management to minimize GPU runtime buffer footprint
- Elimination of auxiliary state management overhead in GPU memory

**Infra 影响**: Significantly improves throughput for long-context LLM serving by mitigating the memory bottleneck of sparse KV caches, allowing for higher request concurrency on existing hardware.

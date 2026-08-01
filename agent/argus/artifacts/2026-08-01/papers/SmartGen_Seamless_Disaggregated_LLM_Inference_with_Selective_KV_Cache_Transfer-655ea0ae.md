# SmartGen: Seamless Disaggregated LLM Inference with Selective KV Cache Transfer

- 来源: arXiv cs.DC
- 链接: <http://arxiv.org/abs/2607.28150v1>
- PDF: <https://arxiv.org/pdf/2607.28150v1>
- 作者: Xuchuan Luo, Jiacheng Shen, Xin Wang, Yangfan Zhou
- 分类: Inference/Serving  ·  score 9/10

## 摘要

Disaggregating the prefill and decoding stages of large language model (LLM) inference into two separate sets of nodes is widely adopted in today's LLM serving systems. However, such an architecture poses significant challenges for self-hosted LLM deployments on rented cloud instances, since transferring enormous key-value (KV) caches between disaggregated nodes can easily saturate the limited inter-node network bandwidth. In this paper, we propose to mitigate the network bottleneck by selectively transferring essential KV cache entries across the two stages. There are two challenges to achieve selective KV cache transfer, i.e., accurate KV selection during the prefill stage, and efficient KV fetching during the decoding stage. To address these challenges, we design SmartGen, a KV cache transfer engine that allows seamless disaggregated LLM inference with three data transfer paths. Specifically, we leverage 1) a profile-based proactive transfer path to identify and push essential KV cache entries to the decoding node during the prefill stage, 2) a parallel on-demand transfer path to simultaneously fetch remote and local KV cache entries during the decoding stage, and 3) a speculative transfer path to finally deliver all KV caches to the decoding node. Experimental results show that SmartGen reduces time-to-second-token by up to 4.3x compared with the typical full KV cache transfer approach while offering comparable subsequent decoding performance and accuracy.

## LLM 分析

> SmartGen mitigates network saturation in disaggregated LLM serving by selectively transferring only essential KV cache entries using a multi-path approach.

**关键创新**:
- Profile-based proactive transfer to push essential KV cache entries during the prefill stage.
- Parallel on-demand transfer path to fetch remote and local KV cache entries simultaneously during decoding.
- Speculative transfer path to ensure full KV cache availability for decoding.
- Selective KV cache selection mechanism to reduce inter-node bandwidth requirements.

**Infra 影响**: Significantly reduces time-to-second-token in disaggregated serving environments, enabling more efficient use of heterogeneous cloud instances by overcoming network bandwidth constraints.

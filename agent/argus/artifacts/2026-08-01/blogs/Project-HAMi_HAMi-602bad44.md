# Project-HAMi/HAMi

- 来源: topic:gpu-virtualization
- 链接: <https://github.com/Project-HAMi/HAMi>
- 内容类型: Jina 全文

---

Title: GitHub - Project-HAMi/HAMi: Heterogeneous GPU Sharing on Kubernetes

URL Source: https://github.com/Project-HAMi/HAMi

Markdown Content:
English version | [中文版](https://github.com/Project-HAMi/HAMi/blob/master/README_cn.md) | [日本語版](https://github.com/Project-HAMi/HAMi/blob/master/README_ja.md)

[![Image 1: HAMi logo](https://github.com/Project-HAMi/HAMi/raw/master/imgs/hami-horizontal-colordark.png)](https://github.com/Project-HAMi/HAMi/blob/master/imgs/hami-horizontal-colordark.png)

[![Image 2: LICENSE](https://camo.githubusercontent.com/72460e3772cf9fcc43fcc10de68f851f5d2874af0bfbd9132f8e9323bc62f1cd/68747470733a2f2f696d672e736869656c64732e696f2f6769746875622f6c6963656e73652f50726f6a6563742d48414d692f48414d692e737667)](https://github.com/Project-HAMi/HAMi/blob/master/LICENSE)[![Image 3: build status](https://github.com/Project-HAMi/HAMi/actions/workflows/ci.yaml/badge.svg)](https://github.com/Project-HAMi/HAMi/actions/workflows/ci.yaml)[![Image 4: Releases](https://camo.githubusercontent.com/f3902fb867f08b01865bf2967974e7ef6d5ab334dd29f44c2ddc33d6b9ff37cc/68747470733a2f2f696d672e736869656c64732e696f2f6769746875622f762f72656c656173652f50726f6a6563742d48414d692f48414d69)](https://github.com/Project-HAMi/HAMi/releases/latest)[![Image 5: OpenSSF Best Practices](https://camo.githubusercontent.com/02bb86405ecb30efed2ed149ab65d8e64a38d7ca811011b89acd5dea5a4df225/68747470733a2f2f7777772e626573747072616374696365732e6465762f70726f6a656374732f393431362f6261646765)](https://www.bestpractices.dev/en/projects/9416)[![Image 6: OpenSSF Scorecard](https://camo.githubusercontent.com/03d5fa3c6da6b38daf834b83fd077f04873bd6d9ba84e6d01f9c7ae642dd2426/68747470733a2f2f6170692e73636f7265636172642e6465762f70726f6a656374732f6769746875622e636f6d2f50726f6a6563742d48414d692f48414d692f6261646765)](https://scorecard.dev/viewer/?uri=github.com/Project-HAMi/HAMi)[![Image 7: Go Report Card](https://camo.githubusercontent.com/17d8b2ae4d40e6d04b9ab5c3d15a678cade93e6c15beb14d83e317490c2a1731/68747470733a2f2f676f7265706f7274636172642e636f6d2f62616467652f6769746875622e636f6d2f50726f6a6563742d48414d692f48414d69)](https://goreportcard.com/report/github.com/Project-HAMi/HAMi)[![Image 8: codecov](https://camo.githubusercontent.com/b913af5c023a14267f65e417f94d87aabcbc87fb26b294cd197bc4e5d85574fd/68747470733a2f2f636f6465636f762e696f2f67682f50726f6a6563742d48414d692f48414d692f6272616e63682f6d61737465722f67726170682f62616467652e7376673f746f6b656e3d524f4d38434d50585a36)](https://codecov.io/gh/Project-HAMi/HAMi)[![Image 9: FOSSA Status](https://camo.githubusercontent.com/ce5401842ecebc69175648a51334696848b99053261e4d02a92db144f102a5eb/68747470733a2f2f6170702e666f7373612e636f6d2f6170692f70726f6a656374732f6769742532426769746875622e636f6d25324650726f6a6563742d48414d6925324648414d692e7376673f747970653d736869656c64)](https://app.fossa.com/projects/git%2Bgithub.com%2FProject-HAMi%2FHAMi?ref=badge_shield)[![Image 10: docker pulls](https://camo.githubusercontent.com/1187fa64f6961274aa91753b1dd4439aea7f69dacbee60f1cabffc6dab70cf40/68747470733a2f2f696d672e736869656c64732e696f2f646f636b65722f70756c6c732f70726f6a65637468616d692f68616d692e737667)](https://hub.docker.com/r/projecthami/hami)[![Image 11: slack](https://camo.githubusercontent.com/a2180626a70266596a679190666a909196e2ac7965936941e1123fc5f05ecc0e/68747470733a2f2f696d672e736869656c64732e696f2f62616467652f736c61636b2d677265656e3f7374796c653d666f722d7468652d6261646765266c6f676f3d736c61636b)](https://cloud-native.slack.com/archives/C07T10BU4R2)[![Image 12: discord](https://camo.githubusercontent.com/10e5bf331b93d7b978161d6c9717780758f71f403dd78e9de27aa1ca52130079/68747470733a2f2f696d672e736869656c64732e696f2f62616467652f646973636f72642d677265793f7374796c653d666f722d7468652d6261646765266c6f676f3d646973636f7264)](https://discord.gg/Amhy7XmbNq)[![Image 13: website](https://camo.githubusercontent.com/b477ad2288b8ee18313748e98c62d811dd6754df89f3f4ad068a0c91b5260c74/68747470733a2f2f696d672e736869656c64732e696f2f62616467652f776562736974652d626c75653f7374796c653d666f722d7468652d6261646765266c6f676f3d72656164746865646f6373)](https://project-hami.io/)

**Kubernetes GPU virtualization and heterogeneous accelerator scheduling for AI infrastructure.**

[![Image 14: HAMi Architecture](https://github.com/Project-HAMi/HAMi/raw/master/imgs/hami-architecture.png)](https://github.com/Project-HAMi/HAMi/blob/master/imgs/hami-architecture.png)

HAMi stands for **Heterogeneous AI Computing Virtualization Middleware**. Formerly known as `k8s-vGPU-scheduler`, HAMi helps platform teams share expensive GPUs and other AI accelerators across Kubernetes workloads, isolate device memory and compute, and schedule pods with device-aware policies without changing application code.

HAMi is a [CNCF Incubating](https://www.cncf.io/projects/) and [CNCF Landscape](https://landscape.cncf.io/?item=orchestration-management--scheduling-orchestration--hami) project. It is also listed in the [CNAI Landscape](https://landscape.cncf.io/?group=cnai&item=cnai--general-orchestration--hami).

[![Image 15: CNCF logo](https://github.com/Project-HAMi/HAMi/raw/master/imgs/cncf-logo.png)](https://github.com/Project-HAMi/HAMi/blob/master/imgs/cncf-logo.png)

## Why HAMi?

[](https://github.com/Project-HAMi/HAMi#why-hami)
AI infrastructure teams often run into the same Kubernetes accelerator problems: whole GPUs are allocated to small jobs, teams compete for scarce devices, different accelerator vendors expose different operational models, and schedulers lack enough device context to place workloads efficiently.

HAMi provides a Kubernetes-native layer for:

*   **Device sharing**: allocate a fraction of a physical accelerator by memory, core, or device count.
*   **Resource isolation**: enforce per-workload accelerator memory and compute limits where the device backend supports it.
*   **Device-aware scheduling**: place pods with topology-aware, binpack, spread, and device-specific scheduling policies.
*   **Heterogeneous AI clusters**: manage NVIDIA GPUs, NPUs, DCUs, MLUs, and other accelerator types through one scheduling and allocation workflow.
*   **Zero application changes**: keep using standard Kubernetes resource requests and limits.
*   **Production operations**: expose metrics, dashboards, WebUI, Helm installation, and community-supported deployment guidance.

## Use Cases

[](https://github.com/Project-HAMi/HAMi#use-cases)
*   Increase GPU utilization in shared Kubernetes AI clusters.
*   Run multi-tenant notebook, training, and inference workloads on the same accelerator pool.
*   Build private cloud AI platforms with fair device allocation and quota control.
*   Operate heterogeneous accelerator clusters across NVIDIA, Ascend, Cambricon, Hygon, Iluvatar, MetaX, Moore Threads, and other vendors.
*   Combine HAMi with Kubernetes schedulers such as kube-scheduler and Volcano for batch AI workloads.

## How It Works

[](https://github.com/Project-HAMi/HAMi#how-it-works)
HAMi is composed of a mutating webhook, scheduler extender, device plugins, and device-specific in-container virtualization components.

```
Pod submission
  -> HAMi mutating webhook
  -> HAMi scheduler filter / score / bind
  -> device allocation written to pod annotations
  -> device plugin Allocate()
  -> container runtime environment
  -> HAMi monitor and metrics
```

## Device Virtualization

[](https://github.com/Project-HAMi/HAMi#device-virtualization)
HAMi lets workloads request only the accelerator resources they need. For example, the following pod asks for one physical NVIDIA GPU with 3 GiB of GPU memory:

resources:
  limits:
    nvidia.com/gpu: 1
    nvidia.com/gpumem: 3000

The workload sees the allocated device resources inside the container, while HAMi coordinates scheduling, allocation, and isolation.

[![Image 16: Before and After Using HAMi](https://github.com/Project-HAMi/HAMi/raw/master/imgs/hami-gpu-sharing-example.png)](https://github.com/Project-HAMi/HAMi/blob/master/imgs/hami-gpu-sharing-example.png)

> Notes:
> 
> 
> 1.   After installing HAMi, the value of `nvidia.com/gpu` registered on the node defaults to the number of vGPUs.
> 2.   When requesting resources in a pod, `nvidia.com/gpu` refers to the number of physical GPUs required by the current pod.

## Supported Devices

[](https://github.com/Project-HAMi/HAMi#supported-devices)
HAMi supports multiple heterogeneous accelerator backends, including GPUs, NPUs, DCUs, MLUs, GCUs, XPUs, and more. Device capabilities vary by vendor, model, driver, and hardware generation.

See the current [HAMi supported devices](https://project-hami.io/docs/userguide/device-supported) page for the maintained support matrix.

## Quick Start

[](https://github.com/Project-HAMi/HAMi#quick-start)
### Prerequisites

[](https://github.com/Project-HAMi/HAMi#prerequisites)
For the NVIDIA device plugin path, prepare:

*   NVIDIA driver >= 440
*   `nvidia-docker` version > 2.0
*   NVIDIA configured as the default runtime for containerd, Docker, or CRI-O
*   Kubernetes >= 1.23
*   glibc >= 2.17
*   Linux kernel >= 3.10
*   Helm > 3.0

### Install With Helm

[](https://github.com/Project-HAMi/HAMi#install-with-helm)
Label GPU nodes so HAMi can manage them:

kubectl label nodes <node-name> gpu=on

Add the HAMi Helm repository:

helm repo add hami-charts https://project-hami.github.io/HAMi/
helm repo update

Install HAMi:

helm install hami hami-charts/hami -n kube-system

Verify that the scheduler and device plugin are running:

kubectl get pods -n kube-system

When `hami-device-plugin` and `hami-scheduler` are both `Running`, submit an example workload:

kubectl apply -f examples/nvidia/default_use.yaml

For the complete installation guide and configuration options, see the [HAMi documentation](https://project-hami.io/docs/get-started/deploy-with-helm/).

## Scheduling Policies

[](https://github.com/Project-HAMi/HAMi#scheduling-policies)
HAMi supports multiple scheduling modes for AI workloads:

*   **binpack**: pack workloads onto fewer nodes or devices to improve consolidation.
*   **spread**: distribute workloads across nodes or devices to reduce contention.
*   **topology-aware scheduling**: choose device combinations based on GPU topology when supported.
*   **dynamic MIG**: create and allocate NVIDIA MIG instances dynamically for supported cards and modes.

HAMi works with the default Kubernetes scheduler path and can also be used with Volcano for batch-oriented AI workloads. See the [HAMi website](https://project-hami.io/docs/) for current scheduler integration guides.

## Observability And WebUI

[](https://github.com/Project-HAMi/HAMi#observability-and-webui)
HAMi exposes metrics for monitoring cluster accelerator usage. After installation, metrics are available through the scheduler monitor endpoint:

```
http://<scheduler-ip>:<monitor-port>/metrics
```

The default monitor port is `31993`. You can change it with Helm values such as `--set scheduler.service.monitorPort=<port>`.

HAMi also provides:

*   [HAMi-WebUI](https://github.com/Project-HAMi/HAMi-WebUI) for visual cluster and device management.
*   Grafana dashboard examples for accelerator monitoring.
*   Benchmark material for evaluating workload behavior and scheduling effects.

[![Image 17: HAMi WebUI](https://github.com/Project-HAMi/HAMi/raw/master/imgs/hami-webui-overview.png)](https://github.com/Project-HAMi/HAMi/blob/master/imgs/hami-webui-overview.png)

## Ecosystem Integrations

[](https://github.com/Project-HAMi/HAMi#ecosystem-integrations)
| Project | What the integration enables |
| --- | --- |
| [vLLM](https://github.com/vllm-project/vllm) | Run inference servers with GPU memory caps, enabling multiple models to share one GPU |
| [Volcano](https://volcano.sh/) | Gang scheduling and queue-based batch scheduling for GPU workloads |
| [Kueue](https://kueue.sigs.k8s.io/) | HAMi resources exposed to Kueue via ResourceTransformation for batch job queueing |
| [Prometheus](https://prometheus.io/) | HAMi exposes per-container GPU metrics including memory usage and utilization |
| [Grafana](https://grafana.com/) | Pre-built dashboard available for visualizing HAMi GPU metrics |
| [NVIDIA GPU Operator](https://github.com/NVIDIA/gpu-operator) | Can coexist with GPU Operator when HAMi manages scheduling and the Operator manages drivers |

## Roadmap, Governance, And Contributing

[](https://github.com/Project-HAMi/HAMi#roadmap-governance-and-contributing)
HAMi is governed by [maintainers](https://github.com/Project-HAMi/HAMi/blob/master/MAINTAINERS.md) and [contributors](https://github.com/Project-HAMi/HAMi/blob/master/AUTHORS.md). Governance is described in the [HAMi community repository](https://github.com/Project-HAMi/community/blob/main/governance.md).

To contribute code, documentation, tests, or device backend improvements, read [CONTRIBUTING.md](https://github.com/Project-HAMi/HAMi/blob/master/CONTRIBUTING.md).

## Community

[](https://github.com/Project-HAMi/HAMi#community)
The HAMi community is open to users, contributors, hardware vendors, and platform teams building Kubernetes-based AI infrastructure.

*   Website: [project-hami.io](https://project-hami.io/)
*   Discord: [Join the HAMi Discord](https://discord.gg/Amhy7XmbNq) (recommended)
*   Slack: [#hami-dev on CNCF Slack](https://cloud-native.slack.com/archives/C07T10BU4R2)
*   Mailing list: [hami-project](https://groups.google.com/forum/#!forum/hami-project)
*   [Meeting notes and agenda](https://docs.google.com/document/d/1YC6hco03_oXbF9IOUPJ29VWEddmITIKIfSmBX8JtGBw/edit#heading=h.g61sgp7w0d0c)
*   Chinese community meeting: Friday 16:00 UTC+8, weekly, [Meeting link](https://meeting.tencent.com/dm/Ntiwq1BICD1P)
*   English community meeting: Wednesday 16:00 UTC+8, biweekly, [Meeting link](https://zoom-lfx.platform.linuxfoundation.org/meeting/95994137931?password=55b961b5-3e8e-4040-8657-0f2d26511f1d)

## Talks And References

[](https://github.com/Project-HAMi/HAMi#talks-and-references)
| Event | Talk |
| --- | --- |
| CHINA CLOUD COMPUTING INFRASTRUCTURE DEVELOPER CONFERENCE, Beijing 2024 | [Unlocking heterogeneous AI infrastructure on k8s clusters](https://live.csdn.net/room/csdnnews/3zwDP09S) |
| KubeDay Japan 2024 | [Unlocking Heterogeneous AI Infrastructure K8s Cluster: Leveraging the Power of HAMi](https://www.youtube.com/watch?v=owoaSb4nZwg) |
| KubeCon + AI_dev Open Source GenAI & ML Summit China 2024 | [Is Your GPU Really Working Efficiently in the Data Center? N Ways to Improve GPU Usage](https://www.youtube.com/watch?v=ApkyK3zLF5Q) |
| KubeCon + AI_dev Open Source GenAI & ML Summit China 2024 | [Unlocking Heterogeneous AI Infrastructure K8s Cluster](https://www.youtube.com/watch?v=kcGXnp_QShs) |
| KubeCon Europe 2024 | [Cloud Native Batch Computing with Volcano: Updates and Future](https://youtu.be/fVYKk6xSOsw) |

## License

[](https://github.com/Project-HAMi/HAMi#license)
HAMi is licensed under the Apache License 2.0. See [LICENSE](https://github.com/Project-HAMi/HAMi/blob/master/LICENSE) for details.

Copyright Contributors to HAMi, established as HAMi a Series of LF Projects, LLC.

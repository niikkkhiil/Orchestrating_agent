<div align="center">

# 🛡️ Self-Healing DevOps Agent

**An AI agent that detects crashed Docker containers and Kubernetes pods, finds the root cause, and fixes them automatically.**

![Python](https://img.shields.io/badge/Python-3.11-blue?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-supported-2496ED?logo=docker&logoColor=white)
![Kubernetes](https://img.shields.io/badge/Kubernetes-supported-326CE5?logo=kubernetes&logoColor=white)
![CrewAI](https://img.shields.io/badge/CrewAI-multi--agent-orange)
[![Model](https://img.shields.io/badge/🤗%20Model-devops--healer--3b-yellow)](https://huggingface.co/nikhiill/devops-healer-3b-gguf)
![License](https://img.shields.io/badge/License-MIT-green)

</div>

---

## Why this exists

When a container or pod crashes, someone has to read the logs, work out *why* (out of memory? bad image tag? missing secret?), and apply the right fix. This agent does that loop for you, in seconds instead of minutes.

**Highlights**

- 🐳☸️ **Docker + Kubernetes** in one agent (`RUNTIME_MODE=docker | k8s | both`)
- 💸 **Zero LLM cost while healthy**: a plain-Python health check runs first; the AI only wakes up when something is actually broken
- 🧠 **Remembers past incidents** with FAISS vector search over container/pod logs
- 🎯 **Targeted fixes**, not blind restarts (raise memory on OOM, prune on disk-full, escalate on config errors)
- 🤖 **Bring your own LLM**: Groq (Llama 3.3 70B) or a local, fine-tuned QLoRA model via Ollama
- 📊 **Traced and alerting**: every run is logged in Langfuse, critical issues go to Slack

---

## How it works

```mermaid
flowchart TD
    A[Health check<br/>plain Python, 0 tokens] -->|all healthy| S[Sleep, then repeat]
    A -->|failure found| B[Monitor agent<br/>finds failed containers / pods]
    B --> C[Analyzer agent<br/>FAISS memory, logs, K8s events]
    C --> D[Executor agent<br/>applies the fix]
    D --> E[Slack alert if critical]
    D --> F[Langfuse trace]
    C -.->|saves incident| M[(FAISS memory)]
    M -.->|recalls similar incidents| C
```

---

## What it can fix

| Runtime | Failure | Automatic action |
| :--- | :--- | :--- |
| 🐳 Docker | Out of memory (exit 137) | Raise memory limit, restart |
| 🐳 Docker | Disk full | Prune unused containers/images/volumes, restart |
| 🐳 Docker | Upstream connection refused | Wait 10s, restart |
| 🐳 Docker | Port conflict / clean exit | Restart |
| 🐳 Docker | Missing config / app crash | Alert Slack (restart on crash) |
| ☸️ K8s | `OOMKilled` | Patch the Deployment's memory limit to `512Mi` |
| ☸️ K8s | `ImagePullBackOff` / `CrashLoopBackOff` | Rolling restart of the Deployment (or recreate the pod) |
| ☸️ K8s | `CreateContainerConfigError` / `Pending` (no capacity) | Alert Slack for a human |

---

## Quick start

**Prerequisites:** Python 3.11+, Docker running, and optionally a Kubernetes cluster (Minikube, Kind, or Docker Desktop). You also need either a [Groq API key](https://console.groq.com) or [Ollama](https://ollama.com) installed.

```bash
# 1. Install
git clone https://github.com/niikkkhiil/Orchestrating_agent.git
cd Orchestrating_agent
python3.11 -m venv orch && source orch/bin/activate
pip install -r requirements.txt

# 2. Configure (see table below)
cp .env.example .env   # then add your GROQ_API_KEY

# 3. Run
cd src && python3 main.py
```

### Configuration (`.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `GROQ_API_KEY` | none | Required when `LLM_PROVIDER=groq` |
| `LLM_PROVIDER` | `groq` | `groq` or `ollama` |
| `LLM_MODEL` | provider default | e.g. `ollama/hf.co/nikhiill/devops-healer-3b-gguf` |
| `RUNTIME_MODE` | `both` | `docker`, `k8s`, or `both` |
| `K8S_NAMESPACE` | `default` | Namespace to watch |
| `SCAN_INTERVAL_SECONDS` | `60` | Seconds between health checks |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | none | Optional tracing |
| `SLACK_WEBHOOK_URL` | none | Optional alerts |

> ⚠️ Never commit `.env`. It is git-ignored and excluded from the Docker image.

### Run with Docker Compose

```bash
docker-compose up --build
```

The compose file mounts the Docker socket, so use `RUNTIME_MODE=docker` here. For Kubernetes, run the agent on your host (or mount a kubeconfig / use an in-cluster ServiceAccount).

---

## Try it

**Docker**
```bash
docker run -d --name test-nginx nginx
docker stop test-nginx          # the agent detects and restarts it
```

**Kubernetes (OOMKilled)**
```bash
minikube start
kubectl create deployment oom-test --image=python:3.11-slim -- \
  python3 -c "x=' '*(80*1024*1024); import time; time.sleep(3600)"
kubectl set resources deployment oom-test --limits=memory=32Mi
# the agent detects the OOMKilled pod and patches the Deployment's memory limit
```

---

## Design decisions

| Decision | Why |
| :--- | :--- |
| Plain-Python health check before any LLM call | Checking 50 containers every minute with an LLM would burn tokens and hit rate limits for nothing. |
| One adapter file per runtime (`tools.py`, `k8s_tools.py`) | Adding ECS or systemd later means adding a file, not rewriting agents or memory. |
| Embed logs, not just the container name, in FAISS | Matching on the name alone returns a stale fix when the same container fails for a new reason. |
| Tools are filtered by `RUNTIME_MODE` | The LLM can't pick a Docker tool for a pod if it never sees one. |

---

## Safety and limitations

This agent **changes your infrastructure** (restarts containers, edits memory limits, prunes Docker, patches Deployments). Before pointing it at anything important:

- Try it on a throwaway Docker host or Minikube first.
- The Docker socket gives the agent full control of the host's Docker daemon. Don't expose it to untrusted workloads.
- For Kubernetes, give it a ServiceAccount with only the RBAC verbs it needs (`get/list` pods, events, logs; `patch` deployments; `delete` pods).
- There is no crash-loop circuit breaker yet, so a workload that fails for a code reason will be restarted every scan.
- The `512Mi` memory bump is fixed, not derived from the current limit.
- It does not exclude itself; don't let it manage its own container.
- Untested at scale: it handles one scan at a time with a single process.

---

## Fine-tuned model (optional)

[`nikhiill/devops-healer-3b-gguf`](https://huggingface.co/nikhiill/devops-healer-3b-gguf) is `Llama-3.2-3B-Instruct` fine-tuned with 4-bit QLoRA on 800 synthetic Docker/K8s failure examples. It outputs a structured diagnosis:

```text
ERROR_TYPE: K8S_OOM_KILLED | ACTION: patch_deployment_memory | SEVERITY: high | ROOT_CAUSE: ...
```

```bash
ollama pull hf.co/nikhiill/devops-healer-3b-gguf
# then in .env:  LLM_PROVIDER=ollama
```

| | |
| :--- | :--- |
| Method | QLoRA (NF4, `r=16`, `alpha=16`, ~0.75% trainable params) |
| General-ability check | ARC-Challenge 0-shot `acc_norm` **44.7% ± 1.5** |
| Known limitation | Trained on synthetic data and a different prompt format than CrewAI uses, so for tool-calling agents Groq is the more reliable choice today |

---

## Project structure

```text
src/
├── main.py            # health check, LLM selection, main loop
└── crew/
    ├── agents.py      # Monitor, Analyzer, Executor
    ├── tasks.py       # task prompts (Docker + K8s)
    ├── tools.py       # Docker, FAISS memory, Slack tools
    ├── k8s_tools.py   # Kubernetes tools
    └── memory.py      # FAISS incident memory
test/                  # component tests
Dockerfile · docker-compose.yml · requirements.txt
```

---

## Roadmap

- [x] Docker monitoring and auto-remediation
- [x] CrewAI multi-agent pipeline, FAISS memory, Langfuse, Slack
- [x] Kubernetes support and zero-token health check
- [x] QLoRA fine-tuned diagnosis model on Hugging Face
- [ ] Real `pytest` suite with mocked Docker/K8s in CI
- [ ] Crash-loop circuit breaker and protected-workload list
- [ ] Q4_K_M quantized model and a domain-specific eval (base vs. fine-tuned)

---

<div align="center">

MIT License · Built by [Nikhil Ganorkar](https://github.com/niikkkhiil)

</div>

# Self-Healing DevOps Agent

An autonomous monitoring and remediation agent for **Docker** and **Kubernetes**. It detects failing containers or pods, diagnoses root causes using **CrewAI + FAISS memory**, and applies targeted fixes automatically.

**Fine-tuned QLoRA model:** [`nikhiill/devops-healer-3b-gguf`](https://huggingface.co/nikhiill/devops-healer-3b-gguf) (Llama-3.2-3B fine-tuned on Docker & Kubernetes failure logs for local Ollama use).

---

## How It Works

```text
Health Pre-Check (Python — 0 LLM tokens when healthy)
        │
        ▼ (only on failure)
  Monitor Agent   ──▶  Detects failed Docker containers & K8s pods
        │
        ▼
  Analyzer Agent  ──▶  Checks FAISS memory → analyzes logs & K8s events → saves incident
        │
        ▼
  Executor Agent  ──▶  Applies targeted fix → alerts Slack if critical
        │
        ▼
  Langfuse Trace  ──▶  Records every scan and remediation
```

---

## Supported Fixes

| Runtime | Failure | Action |
| :--- | :--- | :--- |
| **Docker** | `OOM_KILLED` (Exit 137) | Increase memory limit & restart |
| **Docker** | `DISK_FULL` | Prune unused containers/images/volumes & restart |
| **Docker** | `NETWORK_ERROR` | Wait 10s for dependencies & restart |
| **Docker** | `PORT_CONFLICT` / `CLEAN_EXIT` | Restart container |
| **Docker** | `CONFIG_ERROR` / `APP_CRASH` | Restart (if crash) & alert Slack |
| **Kubernetes** | `K8S_OOM_KILLED` | Patch parent Deployment memory limit (`512Mi`) |
| **Kubernetes** | `K8S_IMAGE_PULL_BACKOFF` / `K8S_CRASH_LOOP` | Rolling restart Deployment (or recreate pod) |
| **Kubernetes** | `K8S_CONFIG_ERROR` / `K8S_UNSCHEDULABLE` | Escalate to Slack for human review |

---

## Project Structure

```text
├── src/
│   ├── main.py              # Entry point, health pre-check, LLM router & loop
│   └── crew/
│       ├── agents.py        # Monitor, Analyzer & Executor agents
│       ├── tasks.py         # Docker & Kubernetes task definitions
│       ├── tools.py         # Docker SDK, FAISS memory & Slack tools
│       ├── k8s_tools.py     # Kubernetes pod, event & Deployment tools
│       └── memory.py        # FAISS vector store (all-MiniLM-L6-v2)
├── test/                    # Component tests
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

---

## Quick Start

### 1. Install
```bash
git clone https://github.com/niikkkhiil/Orchestrating_agent.git
cd Orchestrating_agent
python3.11 -m venv orch && source orch/bin/activate
pip install -r requirements.txt
```

### 2. Configure `.env`
```env
OPENAI_API_KEY=dummy-not-used
GROQ_API_KEY=your-groq-key

RUNTIME_MODE=both              # docker | k8s | both
K8S_NAMESPACE=default
SCAN_INTERVAL_SECONDS=60

# Choose LLM backend: 'groq' or 'ollama' (fine-tuned QLoRA model)
LLM_PROVIDER=groq
# LLM_PROVIDER=ollama
# LLM_MODEL=ollama/hf.co/nikhiill/devops-healer-3b-gguf

# Optional: Observability & Alerts
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://cloud.langfuse.com
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
```

### 3. Run
```bash
cd src && python3 main.py
```
Or with Docker Compose:
```bash
docker-compose up --build
```

---

## Using the Fine-Tuned Model Locally (Ollama)

```bash
ollama pull hf.co/nikhiill/devops-healer-3b-gguf
```
Then set `LLM_PROVIDER=ollama` in `.env`.

* **Base model:** `Llama-3.2-3B-Instruct`
* **Method:** 4-bit QLoRA (`NF4`, `r=16`, `lora_alpha=16`, 800 Docker/K8s incident samples)
* **Retention check (`lm_eval / arc_challenge`):** `44.7% ± 1.5` (`acc_norm`, 0-shot)

---

## Tech Stack

`Python 3.11` · `CrewAI` · `Docker SDK` · `Kubernetes SDK` · `Groq` · `Ollama (QLoRA)` · `FAISS` · `Langfuse` · `Slack` · `GitHub Actions`

---

MIT License · Built by [Nikhil Ganorkar](https://github.com/niikkkhiil)

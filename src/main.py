import os
import time
import logging
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()
os.environ["OPENAI_API_KEY"] = os.getenv("OPENAI_API_KEY", "dummy-not-used")

from langfuse import Langfuse
from crewai import Crew, Process, LLM
from crew.agents import get_monitor_agent, get_analyzer_agent, get_executor_agent
from crew.tasks import get_monitor_task, get_analyzer_task, get_executor_task
from crew.tools import detect_failed_containers
from crew.k8s_tools import detect_failed_pods

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

RUNTIME_MODE = os.getenv("RUNTIME_MODE", "both").lower()
K8S_NAMESPACE = os.getenv("K8S_NAMESPACE", "default")
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL_SECONDS", "60"))

langfuse = Langfuse(
    public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
    secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
    host=os.getenv("LANGFUSE_HOST")
)


def get_llm() -> LLM:
    """Select LLM backend via .env: 'groq' (default) or 'ollama' (fine-tuned QLoRA model)."""
    provider = os.getenv("LLM_PROVIDER", "groq").lower()

    if provider == "ollama":
        model_name = os.getenv("LLM_MODEL", "ollama/hf.co/nikhiill/devops-healer-3b-gguf")
        base_url = os.getenv("OLLAMA_HOST", "http://localhost:11434")
        logging.info(f"Using local Ollama QLoRA model: {model_name} ({base_url})")
        return LLM(model=model_name, base_url=base_url)

    model_name = os.getenv("LLM_MODEL", "groq/llama-3.3-70b-versatile")
    logging.info(f"Using Groq LLM: {model_name}")
    return LLM(
        model=model_name,
        api_key=os.getenv("GROQ_API_KEY")
    )


llm = get_llm()


def has_unhealthy_workloads() -> bool:
    """Fast pure-Python pre-check so we spend 0 LLM tokens when all workloads are healthy."""
    unhealthy = False

    if RUNTIME_MODE in ("docker", "both"):
        try:
            docker_status = detect_failed_containers.run("")
            if "All containers are healthy" not in docker_status:
                logging.warning(f"Unhealthy Docker containers detected:\n{docker_status}")
                unhealthy = True
        except Exception as e:
            logging.warning(f"Docker pre-check skipped: {e}")

    if RUNTIME_MODE in ("k8s", "both"):
        try:
            k8s_status = detect_failed_pods.run(K8S_NAMESPACE)
            if "Error checking Kubernetes pods" in k8s_status:
                logging.warning(k8s_status)
            elif "are healthy" not in k8s_status:
                logging.warning(f"Unhealthy Kubernetes pods detected:\n{k8s_status}")
                unhealthy = True
        except Exception as e:
            logging.warning(f"Kubernetes pre-check skipped: {e}")

    return unhealthy


def run_crew():
    monitor = get_monitor_agent(llm)
    analyzer = get_analyzer_agent(llm)
    executor = get_executor_agent(llm)

    monitor_task = get_monitor_task(monitor)
    analyzer_task = get_analyzer_task(analyzer, [monitor_task])
    executor_task = get_executor_task(executor, [analyzer_task])

    return Crew(
        agents=[monitor, analyzer, executor],
        tasks=[monitor_task, analyzer_task, executor_task],
        process=Process.sequential,
        verbose=True
    )


def main():
    logging.info(f"Starting Self-Healing Agent (RUNTIME_MODE={RUNTIME_MODE}, K8S_NAMESPACE={K8S_NAMESPACE})...")
    try:
        langfuse.auth_check()
        logging.info("Langfuse tracing active")
    except Exception as e:
        logging.warning(f"Langfuse auth check failed (continuing anyway): {e}")

    while True:
        logging.info(f"Health pre-check at {datetime.now().strftime('%H:%M:%S')}")

        if not has_unhealthy_workloads():
            logging.info(f"All workloads healthy — skipping LLM scan (0 tokens used). Next check in {SCAN_INTERVAL}s.\n")
            time.sleep(SCAN_INTERVAL)
            continue

        with langfuse.start_as_current_observation(
            name="self-healing-scan"
        ) as observation:
            try:
                logging.info(f"Failure detected! Launching CrewAI self-healing pipeline...")
                crew = run_crew()
                result = crew.kickoff()

                observation.update(
                    input={
                        "scan_time": datetime.now().isoformat(),
                        "runtime_mode": RUNTIME_MODE,
                        "k8s_namespace": K8S_NAMESPACE,
                    },
                    output={"result": str(result), "status": "success"}
                )
                logging.info(f"Healing complete:\n{result}")

            except Exception as e:
                error_msg = str(e)
                observation.update(
                    output={"status": "error", "error": error_msg}
                )
                if "rate_limit_exceeded" in error_msg:
                    logging.warning("Groq rate limit — waiting 2 minutes...")
                    time.sleep(120)
                    continue
                else:
                    logging.error(f"Error: {e}")

        langfuse.flush()
        logging.info(f"Next check in {SCAN_INTERVAL}s...\n")
        time.sleep(SCAN_INTERVAL)


if __name__ == "__main__":
    main()
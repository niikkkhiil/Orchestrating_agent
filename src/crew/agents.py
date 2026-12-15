import os
from crewai import Agent
from crew.tools import (
    detect_failed_containers,
    get_container_logs,
    restart_container,
    search_incidents,
    save_incident,
    analyze_error_type,
    smart_fix,
    slack_alert,
    prune_docker
)
from crew.k8s_tools import (
    detect_failed_pods,
    analyze_k8s_pod,
    smart_fix_k8s
)


def _get_runtime_mode() -> str:
    return os.getenv("RUNTIME_MODE", "both").lower()


def get_monitor_agent(llm):
    mode = _get_runtime_mode()
    tools = []
    if mode in ("docker", "both"):
        tools.append(detect_failed_containers)
    if mode in ("k8s", "both"):
        tools.append(detect_failed_pods)

    return Agent(
        role="Infrastructure Monitor",
        goal="Detect any Docker containers or Kubernetes pods that are failing, crashed, or unhealthy",
        backstory="""Expert infrastructure monitoring specialist across Docker and Kubernetes.
        Vigilant and precise — always first to spot failing containers or unhealthy pods.""",
        tools=tools,
        llm=llm,
        allow_delegation=False,
        max_iter=5,
        verbose=True
    )


def get_analyzer_agent(llm):
    mode = _get_runtime_mode()
    tools = [search_incidents, save_incident]
    if mode in ("docker", "both"):
        tools.extend([get_container_logs, analyze_error_type])
    if mode in ("k8s", "both"):
        tools.append(analyze_k8s_pod)

    return Agent(
        role="Failure Analyst",
        goal="""Analyze Docker container and Kubernetes pod failures deeply. Check FAISS memory first,
        then detect the specific error type to recommend the right fix.""",
        backstory="""Senior DevOps/SRE engineer specializing in diagnosing Docker and Kubernetes failures.
        You check FAISS memory first, then use `analyze_error_type` (for Docker) or `analyze_k8s_pod`
        (for Kubernetes) to pinpoint the exact root cause.""",
        tools=tools,
        llm=llm,
        allow_delegation=False,
        max_iter=6,
        verbose=True
    )


def get_executor_agent(llm):
    mode = _get_runtime_mode()
    tools = [slack_alert]
    if mode in ("docker", "both"):
        tools.extend([smart_fix, restart_container, prune_docker])
    if mode in ("k8s", "both"):
        tools.append(smart_fix_k8s)

    return Agent(
        role="Infrastructure Executor",
        goal="""Apply the smartest targeted fix based on runtime and error type.
        Use `smart_fix` for Docker containers and `smart_fix_k8s` for Kubernetes pods.
        Alert Slack when human intervention is needed.""",
        backstory="""Reliable SRE executor who applies targeted remediations — scaling memory on OOM,
        pruning on disk full, rolling restarts on crash loops — and escalates critical issues to Slack.""",
        tools=tools,
        llm=llm,
        allow_delegation=False,
        max_iter=5,
        verbose=True
    )
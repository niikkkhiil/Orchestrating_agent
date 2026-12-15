import os
from crewai import Task


def get_monitor_task(agent):
    runtime_mode = os.getenv("RUNTIME_MODE", "both").lower()
    k8s_namespace = os.getenv("K8S_NAMESPACE", "default")

    if runtime_mode == "docker":
        scan_instruction = "Use `detect_failed_containers` to scan all Docker containers."
    elif runtime_mode == "k8s":
        scan_instruction = f"Use `detect_failed_pods` with namespace '{k8s_namespace}' to scan all Kubernetes pods."
    else:
        scan_instruction = (
            f"1. Use `detect_failed_containers` to scan all Docker containers.\n"
            f"2. Use `detect_failed_pods` with namespace '{k8s_namespace}' to scan all Kubernetes pods."
        )

    return Task(
        description=f"""
        {scan_instruction}
        For every failed container or pod, clearly report its Runtime (DOCKER or K8S), exact Name, Namespace (for K8S, or N/A for DOCKER), and Status.
        If all containers and pods are healthy, reply exactly: All workloads are healthy.
        """,
        expected_output="""All workloads are healthy. OR a list of failed workloads:
Runtime: <DOCKER or K8S>
Name: <container_or_pod_name>
Namespace: <namespace or N/A>
Status: <status>""",
        agent=agent
    )


def get_analyzer_task(agent, context):
    return Task(
        description="""
        Read the monitor output carefully.
        If all workloads are healthy, report 'All workloads are healthy.' and stop — do NOT call any tools.

        Otherwise, for EACH failed workload:
        1. Call `search_incidents` with the exact workload Name to check FAISS memory first.
        2. If NO MEMORY HIT:
           - If Runtime is DOCKER: call `analyze_error_type` with the exact container Name.
           - If Runtime is K8S: call `analyze_k8s_pod` with format 'pod_name|||namespace'.
           - Then call `save_incident` with format 'name|||actual_error_type|||actual_action' (replace with real detected values, never literal placeholders).
        3. Report the Runtime, Name, Namespace, Error Type, Source (MEMORY or ANALYSIS), and Action for each failed workload.
        """,
        expected_output="""All workloads are healthy. OR for each failed workload:
Runtime: <DOCKER or K8S>
Name: <container_or_pod_name>
Namespace: <namespace or N/A>
Error Type: <actual_error_type>
Source: <MEMORY or ANALYSIS>
Action: <recommended_action>""",
        agent=agent,
        context=context
    )


def get_executor_task(agent, context):
    return Task(
        description="""
        Read the analyzer output carefully.
        If all workloads are healthy, report 'All workloads are healthy.' and stop — do NOT call any tools.

        Otherwise, for EACH failed workload:
        1. If Runtime is DOCKER: call `smart_fix` with format 'container_name|||error_type'.
        2. If Runtime is K8S: call `smart_fix_k8s` with format 'pod_name|||error_type|||namespace'.
        3. If Error Type contains CRASH, CONFIG_ERROR, UNSCHEDULABLE, or UNKNOWN, ALSO call `slack_alert` with a clear summary including Runtime, Name, Error Type, and Action taken.
        Report the final result for each workload.
        """,
        expected_output="""All workloads are healthy. OR for each failed workload:
Runtime: <DOCKER or K8S>
Name: <container_or_pod_name>
Action taken: <action>
Result: <success/failed>
Alert sent: <yes/no>
Final status: <running/needs attention>""",
        agent=agent,
        context=context
    )
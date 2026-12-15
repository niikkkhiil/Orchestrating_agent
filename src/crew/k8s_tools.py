from datetime import datetime, timezone
from kubernetes import client, config
from crewai.tools import tool


def get_k8s_clients():
    """Load K8s config (local kubeconfig or in-cluster) and return CoreV1 and AppsV1 APIs."""
    try:
        config.load_kube_config()
    except Exception:
        config.load_incluster_config()
    return client.CoreV1Api(), client.AppsV1Api()


@tool("detect_failed_pods")
def detect_failed_pods(namespace: str = "default") -> str:
    """Detects unhealthy Kubernetes pods (CrashLoopBackOff, OOMKilled, ImagePullBackOff, CreateContainerConfigError, Failed)."""
    try:
        ns = namespace.strip() if isinstance(namespace, str) and namespace.strip() else "default"
        v1, _ = get_k8s_clients()
        pods = v1.list_namespaced_pod(namespace=ns).items

        issues = []
        for pod in pods:
            name = pod.metadata.name
            phase = pod.status.phase

            for cs in (pod.status.container_statuses or []):
                waiting = cs.state.waiting
                terminated = cs.state.terminated
                last_term = cs.last_state.terminated if cs.last_state else None

                if waiting and waiting.reason in [
                    "CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError"
                ]:
                    reason = waiting.reason
                    if last_term and last_term.reason == "OOMKilled":
                        reason = "OOMKilled (CrashLoopBackOff)"
                    issues.append(f"Pod: {name} | Namespace: {ns} | Status: {reason}")

                elif terminated and terminated.exit_code != 0:
                    issues.append(
                        f"Pod: {name} | Namespace: {ns} | Status: {terminated.reason} (Exit {terminated.exit_code})"
                    )

            if phase in ["Failed", "Unknown"]:
                issues.append(f"Pod: {name} | Namespace: {ns} | Status: {phase}")

        if not issues:
            return f"All pods in namespace '{ns}' are healthy."
        return "\n".join(issues)
    except Exception as e:
        return f"Error checking Kubernetes pods: {e}"


@tool("analyze_k8s_pod")
def analyze_k8s_pod(pod_and_ns: str) -> str:
    """Analyze a failed Kubernetes pod's logs, exit code, and K8s Events. Input: 'pod_name' or 'pod_name|||namespace'"""
    try:
        parts = str(pod_and_ns).split("|||")
        pod_name = parts[0].strip()
        ns = parts[1].strip() if len(parts) > 1 and parts[1].strip() else "default"

        v1, _ = get_k8s_clients()
        pod = v1.read_namespaced_pod(name=pod_name, namespace=ns)

        # 1. Inspect container status, waiting reason, and last termination reason
        waiting_reason = ""
        term_reason = ""
        exit_code = 0
        for cs in (pod.status.container_statuses or []):
            if cs.state.waiting:
                waiting_reason = cs.state.waiting.reason or ""
            if cs.last_state and cs.last_state.terminated:
                term_reason = cs.last_state.terminated.reason or ""
                exit_code = cs.last_state.terminated.exit_code
            elif cs.state.terminated:
                term_reason = cs.state.terminated.reason or ""
                exit_code = cs.state.terminated.exit_code

        # 2. Fetch last 50 lines of Pod logs
        try:
            logs = v1.read_namespaced_pod_log(name=pod_name, namespace=ns, tail_lines=50)
        except Exception:
            logs = ""

        # 3. Fetch K8s Warning Events for this Pod (crucial for ImagePullBackOff & missing Secrets!)
        events = v1.list_namespaced_event(
            namespace=ns,
            field_selector=f"involvedObject.name={pod_name}"
        ).items
        event_msgs = " | ".join(e.message for e in events[-5:] if e.message)

        if term_reason == "OOMKilled" or exit_code == 137 or "out of memory" in logs.lower():
            return "ERROR_TYPE: K8S_OOM_KILLED | ACTION: patch_deployment_memory | SEVERITY: high"
        elif waiting_reason in ["ImagePullBackOff", "ErrImagePull"] or "failed to pull image" in event_msgs.lower():
            return f"ERROR_TYPE: K8S_IMAGE_PULL_BACKOFF | ACTION: rollback_deployment | SEVERITY: high | EVENTS: {event_msgs}"
        elif waiting_reason == "CreateContainerConfigError" or "secret" in event_msgs.lower() or "configmap" in event_msgs.lower():
            return f"ERROR_TYPE: K8S_CONFIG_ERROR | ACTION: slack_alert | SEVERITY: critical | EVENTS: {event_msgs}"
        elif waiting_reason == "CrashLoopBackOff" or exit_code != 0:
            return f"ERROR_TYPE: K8S_CRASH_LOOP | ACTION: restart_pod | SEVERITY: high | LOGS: {logs[:200]}"
        elif pod.status.phase == "Pending" and "insufficient" in event_msgs.lower():
            return f"ERROR_TYPE: K8S_UNSCHEDULABLE | ACTION: slack_alert | SEVERITY: critical | EVENTS: {event_msgs}"
        else:
            return f"ERROR_TYPE: UNKNOWN | ACTION: restart_pod | SEVERITY: medium | EVENTS: {event_msgs}"

    except Exception as e:
        return f"Error analyzing pod: {e}"


@tool("smart_fix_k8s")
def smart_fix_k8s(pod_error_ns: str) -> str:
    """Apply the right Kubernetes fix based on error type. Input: 'pod_name|||error_type' or 'pod_name|||error_type|||namespace'"""
    try:
        parts = str(pod_error_ns).split("|||")
        pod_name = parts[0].strip()
        error_type = parts[1].strip().upper() if len(parts) > 1 else "UNKNOWN"
        ns = parts[2].strip() if len(parts) > 2 and parts[2].strip() else "default"

        v1, apps_v1 = get_k8s_clients()
        pod = v1.read_namespaced_pod(name=pod_name, namespace=ns)

        # Find parent Deployment name from pod labels orReplicaSet owner reference
        app_label = (pod.metadata.labels or {}).get("app")
        deploy_name = app_label or "-".join(pod_name.split("-")[:-2])

        if "OOM_KILLED" in error_type:
            # Patch the parent Deployment's memory limit to 512Mi
            deployment = apps_v1.read_namespaced_deployment(name=deploy_name, namespace=ns)
            container_name = deployment.spec.template.spec.containers[0].name
            patch_body = {
                "spec": {
                    "template": {
                        "spec": {
                            "containers": [{
                                "name": container_name,
                                "resources": {
                                    "limits": {"memory": "512Mi"},
                                    "requests": {"memory": "256Mi"}
                                }
                            }]
                        }
                    }
                }
            }
            apps_v1.patch_namespaced_deployment(name=deploy_name, namespace=ns, body=patch_body)
            return f"Patched Deployment '{deploy_name}' memory limit to 512Mi in namespace '{ns}' for OOMKilled pod {pod_name}"

        elif "IMAGE_PULL_BACKOFF" in error_type or "CRASH_LOOP" in error_type:
            # Trigger a rolling restart on the Deployment (or delete the pod so ReplicaSet recreates it)
            try:
                now = datetime.now(timezone.utc).isoformat()
                patch_body = {
                    "spec": {
                        "template": {
                            "metadata": {
                                "annotations": {"kubectl.kubernetes.io/restartedAt": now}
                            }
                        }
                    }
                }
                apps_v1.patch_namespaced_deployment(name=deploy_name, namespace=ns, body=patch_body)
                return f"Triggered rolling restart on Deployment '{deploy_name}' in namespace '{ns}'"
            except Exception:
                v1.delete_namespaced_pod(name=pod_name, namespace=ns)
                return f"Deleted crashing pod '{pod_name}' in namespace '{ns}' — ReplicaSet will recreate it"

        elif "CONFIG_ERROR" in error_type or "UNSCHEDULABLE" in error_type:
            return f"Skipped restart for '{pod_name}' ({error_type} requires human fix via Slack alert)"

        else:
            v1.delete_namespaced_pod(name=pod_name, namespace=ns)
            return f"Deleted pod '{pod_name}' in namespace '{ns}' to force fresh reschedule"

    except Exception as e:
        return f"Kubernetes fix failed: {e}"
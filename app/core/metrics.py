from prometheus_client import Counter, REGISTRY


_registered_counter = REGISTRY._names_to_collectors.get("guardrail_action")

if _registered_counter is None:
    GUARDRAIL_ACTION_COUNTER = Counter(
        "guardrail_action_total",
        "Total number of guardrail routing decisions made",
        ["action", "risk_profile"],
    )
elif isinstance(_registered_counter, Counter):
    GUARDRAIL_ACTION_COUNTER = _registered_counter
else:
    raise TypeError(
        "Prometheus metric name 'guardrail_action' is registered by a non-Counter collector"
    )

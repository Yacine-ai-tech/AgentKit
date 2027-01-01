from agentkit_mcp.core.policy import DESTRUCTIVE, PolicyEngine, ToolPolicy
from agentkit_mcp.core.receipts import generate_key, sign

ARGS = {"annotation_id": 7}


def engine(monkeypatch, public_key):
    monkeypatch.setenv("AGENTKIT_ALLOW_WRITES", "true")
    monkeypatch.setenv("AGENTKIT_SCOPES", "*")
    monkeypatch.setenv("AGENTKIT_APPROVAL_TOKEN", "shared-secret")
    monkeypatch.setenv("AGENTKIT_APPROVAL_PUBLIC_KEY", public_key)
    result = PolicyEngine()
    result.register(ToolPolicy(name="retract", effect=DESTRUCTIVE))
    return result


def check(policy, receipt, args=ARGS):
    return policy.check("retract", args=args, approval_token=receipt)


def test_a_receipt_authorises_exactly_one_call(monkeypatch):
    private, public = generate_key()
    policy = engine(monkeypatch, public)
    receipt = sign(private, "retract", ARGS)
    assert check(policy, receipt).allowed
    assert "already used" in check(policy, receipt).reason


def test_a_receipt_is_bound_to_tool_arguments_and_time(monkeypatch):
    private, public = generate_key()
    policy = engine(monkeypatch, public)
    assert "other arguments" in check(policy, sign(private, "retract", ARGS), {"annotation_id": 8}).reason
    assert "another tool" in check(policy, sign(private, "delete_all", ARGS)).reason
    assert "expired" in check(policy, sign(private, "retract", ARGS, ttl_seconds=-1)).reason


def test_another_key_and_the_shared_token_are_refused(monkeypatch):
    _, public = generate_key()
    stranger, _ = generate_key()
    policy = engine(monkeypatch, public)
    assert "signature" in check(policy, sign(stranger, "retract", ARGS)).reason
    assert not check(policy, "shared-secret").allowed

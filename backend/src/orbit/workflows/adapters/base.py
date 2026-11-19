"""The step-adapter interface every workflow capability implements.

An adapter declares which operations it can record and replay, where they run,
their side-effect class, and how to turn recorded activity into steps. The
engine never special-cases a capability; adding one means adding an adapter
that passes tests/adapter_contract.py.
"""
from dataclasses import dataclass, field
from typing import Any

EFFECTS = ("read", "local", "write", "consequential")


@dataclass
class OpSpec:
    runs_on: str            # "backend" or "device"
    effect: str             # one of EFFECTS (the default class; classify() may raise it)
    args: dict              # arg name -> {"type": "text|url|matcher|fields|list|number|json|document|bool", "required": bool}
    reentry: bool = False   # safe to repeat to restore context after resume (reads only)
    model_insertable: bool = False  # the assistant may add this step to a draft without a trace event


@dataclass
class StepResult:
    status: str                       # done | waiting_approval | waiting_user | waiting_device | failed | rejected | unknown
    output: Any = None
    data: dict = field(default_factory=dict)  # persisted in the checkpoint (action IDs, phase, guidance request)
    error: str | None = None
    code: str | None = None


class Adapter:
    capability = ""
    ops: dict[str, OpSpec] = {}

    def available(self, uid) -> bool:
        return True

    def classify(self, step) -> str:
        spec = self.ops[step["op"]]
        return "consequential" if step.get("consequential") else spec.effect

    def from_events(self, events) -> list[dict]:
        """Turn this capability's trace events (in order) into draft steps with literal args."""
        return []

    def sites(self, step) -> set[str]:
        return set()

    def connections(self, step) -> set[str]:
        return set()

    def validate(self, step, definition) -> list[str]:
        spec = self.ops.get(step.get("op"))
        if spec is None:
            return [f"{self.capability} has no operation {step.get('op')!r}."]
        errors = []
        args = step.get("args") or {}
        for name, rule in spec.args.items():
            if rule.get("required") and name not in args:
                errors.append(f"Step {step['id']} needs {name}.")
        errors += [f"Step {step['id']} has an unknown argument {name!r}." for name in args if name not in spec.args]
        return errors

    async def execute(self, ctx, step) -> StepResult:
        raise NotImplementedError

    async def reconcile(self, ctx, step, checkpoint) -> StepResult | None:
        """Called while the step waits for an approval; return None to keep waiting."""
        return None

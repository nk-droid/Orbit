"""Helpers for the memory tests: a Fernet key, devices with memory on, and short request wrappers."""
from uuid import uuid4
from cryptography.fernet import Fernet
from task_helpers import Device

KEY = Fernet.generate_key().decode()

def turn_on(device, learn=True):
    reply = device.post("/api/memory/settings", json={"enabled": True, "learn": learn})
    assert reply.status_code == 200, reply.text
    return reply.json()

def start(device, continue_id=None, operation=None):
    body = {"operationId": operation or str(uuid4())}
    if continue_id: body["continue"] = continue_id
    return device.post("/api/conversations", json=body)

def started(device, continue_id=None):
    reply = start(device, continue_id)
    assert reply.status_code == 200, reply.text
    return reply.json()

class Speaker:
    """One device's upload sequence, like the client buffer."""
    def __init__(self, device, conversation_id):
        self.device, self.conversation_id, self.seq = device, conversation_id, 0
    def say(self, *pairs, expect=200):
        turns = []
        for role, text in pairs:
            turns.append({"seq": self.seq, "role": role, "text": text}); self.seq += 1
        reply = self.device.post(f"/api/conversations/{self.conversation_id}/turns", json={"turns": turns})
        assert reply.status_code == expect, reply.text
        return reply

def remember(device, text, by="assistant", conversation_id=None, kind="fact", operation=None):
    body = {"operationId": operation or str(uuid4()), "text": text, "kind": kind, "by": by}
    if conversation_id: body["conversationId"] = conversation_id
    return device.post("/api/memory", json=body)

def memories(device, **params):
    reply = device.get("/api/memory", params=params)
    assert reply.status_code == 200, reply.text
    return reply.json()["items"]

def detail(reply): return reply.json()["detail"]

__all__ = ["Device", "KEY", "turn_on", "start", "started", "Speaker", "remember", "memories", "detail"]

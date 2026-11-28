from typing import Callable


class FakeLLM:
    """Scripted LLM: call(kind, messages) pops the next reply for `kind`."""

    def __init__(self, script: dict):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list = []

    def call(self, kind: str, messages: list) -> str:
        self.calls.append((kind, messages))
        queue = self.script.get(kind)
        if not queue:
            raise AssertionError(f"FakeLLM: no scripted reply left for kind {kind!r}")
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeWorld:
    """Fake mock-world: schemas plus named handlers; records calls."""

    def __init__(self, schemas: list, handlers: dict):
        self.schemas = schemas
        self.handlers = handlers
        self.calls: list = []

    def call(self, name: str, args: dict) -> dict:
        self.calls.append((name, args))
        if name not in self.handlers:
            raise KeyError(f"FakeWorld: unknown tool {name!r}")
        return self.handlers[name](args)

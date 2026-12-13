from dataclasses import dataclass, field


@dataclass
class SkillResult:
    name: str
    content: str
    error: str | None = None

    def ok(self) -> bool:
        return not self.error and bool(self.content)

    def to_context_block(self) -> str:
        if not self.ok():
            return ""
        return f"[{self.name.upper()} 스킬 결과]\n{self.content}"

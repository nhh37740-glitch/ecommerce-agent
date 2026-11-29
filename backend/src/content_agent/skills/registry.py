"""直播带货 SOP Skills 渐进加载注册表。"""

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

SKILLS_DIR = Path(__file__).resolve().parent.parent / "configs" / "skills"


class SkillMetadata(BaseModel):
    """单个可按需加载的直播运营 Skill 轻量索引元数据。"""

    name: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    trigger_intents: list[str] = Field(default_factory=list)
    estimated_tokens: int = Field(default=160, gt=0)
    implemented: bool = True


class SkillDefinition(SkillMetadata):
    """完整 Skill SOP 内容（仅在路由命中后按需加载）。"""

    sop_steps: list[str] = Field(default_factory=list)
    script_templates: list[str] = Field(default_factory=list)
    action_cues: list[str] = Field(default_factory=list)
    guardrail_notes: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class SkillSelectionResult:
    """渐进加载结果及 Token 节省统计。"""

    loaded_skills: list[SkillDefinition]
    tokens_loaded: int
    full_catalog_tokens: int
    tokens_saved: int


class ProgressiveSkillRegistry:
    """按意图与直播阶段渐进加载 Skill 的注册表。"""

    def __init__(self, skills_dir: Path | None = None) -> None:
        self._dir = skills_dir or SKILLS_DIR
        self._index: dict[str, tuple[SkillMetadata, Path]] = {}
        self._cache: dict[str, SkillDefinition] = {}
        self._scan_metadata()

    def _scan_metadata(self) -> None:
        for path in sorted(self._dir.glob("*.yaml")):
            with path.open("r", encoding="utf-8") as fh:
                raw = yaml.safe_load(fh)
            if not isinstance(raw, dict):
                raise ValueError(f"Skill 配置必须为映射对象: {path}")
            meta = SkillMetadata.model_validate(raw)
            self._index[meta.name] = (meta, path)

    def list_metadata(self) -> list[SkillMetadata]:
        """返回全量 Skill 轻量索引。"""
        return [meta for meta, _ in self._index.values()]

    def select_skills(self, intent_tags: list[str], stage: str) -> list[str]:
        """实现 SkillRegistry 协议，按意图与阶段筛选需加载的 Skill 名称。"""
        intent_set = set(intent_tags)
        selected: list[str] = []
        for name, (meta, _) in self._index.items():
            if intent_set & set(meta.trigger_intents):
                selected.append(name)

        if ("促单" in stage or "stage_closing" in intent_set) and "promo-closing" in self._index:
            if "promo-closing" not in selected:
                selected.append("promo-closing")

        if not selected and "product-qa" in self._index:
            selected.append("product-qa")
        return selected

    def load_skill(self, name: str) -> SkillDefinition:
        """按需读取并缓存单个完整 Skill YAML。"""
        if name in self._cache:
            return self._cache[name]
        if name not in self._index:
            raise KeyError(f"未知 Skill: {name}")
        _, path = self._index[name]
        with path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        definition = SkillDefinition.model_validate(raw)
        self._cache[name] = definition
        return definition

    def select_and_load(self, intent_tags: list[str], stage: str) -> SkillSelectionResult:
        """路由并渐进加载命中的 Skill，统计相对全量注入节省的 Token。"""
        names = self.select_skills(intent_tags, stage)
        loaded = [self.load_skill(name) for name in names]
        full_tokens = sum(meta.estimated_tokens for meta, _ in self._index.values())
        loaded_tokens = sum(item.estimated_tokens for item in loaded)
        return SkillSelectionResult(
            loaded_skills=loaded,
            tokens_loaded=loaded_tokens,
            full_catalog_tokens=full_tokens,
            tokens_saved=max(0, full_tokens - loaded_tokens),
        )

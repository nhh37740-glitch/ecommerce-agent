"""直播带货 SOP Skills 渐进加载包。"""

from content_agent.skills.registry import (
    ProgressiveSkillRegistry,
    SkillDefinition,
    SkillMetadata,
    SkillSelectionResult,
)

PLANNED_SKILLS: tuple[SkillMetadata, ...] = tuple(ProgressiveSkillRegistry().list_metadata())

__all__ = [
    "PLANNED_SKILLS",
    "ProgressiveSkillRegistry",
    "SkillDefinition",
    "SkillMetadata",
    "SkillSelectionResult",
]

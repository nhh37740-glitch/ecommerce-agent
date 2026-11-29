"""基于 Aho-Corasick 自动机的确定性广告法合规护栏模块。"""

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from content_agent.config_loader import ProhibitedTermEntry, load_prohibited_words


@dataclass(frozen=True)
class ComplianceHit:
    """单次命中的违禁词及位置区间。"""

    term: str
    category: str
    severity: str
    replacement: str
    start: int
    end: int


@dataclass(frozen=True)
class ComplianceResult:
    """合规检查与安全改写完整结果。"""

    original_text: str
    safe_text: str
    status: Literal["通过", "已替换违规词", "拦截"]
    hits: list[ComplianceHit]


class _TrieNode:
    """AC 自动机内部节点。"""

    __slots__ = ("children", "fail", "outputs")

    def __init__(self) -> None:
        self.children: dict[str, _TrieNode] = {}
        self.fail: _TrieNode | None = None
        self.outputs: list[ProhibitedTermEntry] = []


class AhoCorasickMatcher:
    """纯 Python 实现的 O(N + Z) 多模式匹配器，支持重叠词最长匹配消歧。"""

    def __init__(self, entries: list[ProhibitedTermEntry]) -> None:
        self._root = _TrieNode()
        self._build_trie(entries)
        self._build_failure_links()

    def _build_trie(self, entries: list[ProhibitedTermEntry]) -> None:
        for entry in entries:
            node = self._root
            for ch in entry.term:
                node = node.children.setdefault(ch, _TrieNode())
            node.outputs.append(entry)

    def _build_failure_links(self) -> None:
        queue: deque[_TrieNode] = deque()
        for child in self._root.children.values():
            child.fail = self._root
            queue.append(child)

        while queue:
            current = queue.popleft()
            for ch, child in current.children.items():
                fail_node = current.fail
                while fail_node is not None and ch not in fail_node.children:
                    fail_node = fail_node.fail
                child.fail = fail_node.children[ch] if fail_node is not None else self._root
                if child.fail.outputs:
                    child.outputs.extend(child.fail.outputs)
                queue.append(child)

    def find_matches(self, text: str) -> list[ComplianceHit]:
        """扫描文本并返回按非重叠最长匹配筛选后的命中列表。"""
        raw_hits: list[ComplianceHit] = []
        node = self._root

        for idx, ch in enumerate(text):
            while node is not self._root and ch not in node.children:
                assert node.fail is not None
                node = node.fail
            node = node.children.get(ch, self._root)
            for entry in node.outputs:
                end = idx + 1
                start = end - len(entry.term)
                raw_hits.append(
                    ComplianceHit(
                        term=entry.term,
                        category=entry.category,
                        severity=entry.severity,
                        replacement=entry.replacement,
                        start=start,
                        end=end,
                    )
                )

        if not raw_hits:
            return []

        # 优先保留起点更早、同起点更长的匹配，避免短词破坏长词整体替换。
        raw_hits.sort(key=lambda item: (item.start, -(item.end - item.start)))
        selected: list[ComplianceHit] = []
        cursor = 0
        for hit in raw_hits:
            if hit.start >= cursor:
                selected.append(hit)
                cursor = hit.end
        return selected


class RuleComplianceGuardrail:
    """广告法违禁词确定性拦截与安全替换护栏。"""

    def __init__(self, config_path: Path | None = None) -> None:
        config = load_prohibited_words(config_path)
        dedup: dict[str, ProhibitedTermEntry] = {}
        for item in config.terms:
            dedup[item.term] = item
        self._entries = list(dedup.values())
        self._matcher = AhoCorasickMatcher(self._entries)

    @property
    def term_count(self) -> int:
        """返回已加载的唯一违禁词总数。"""
        return len(self._entries)

    def inspect(self, text: str) -> ComplianceResult:
        """执行完整合规检测、替换改写与状态判定。"""
        hits = self._matcher.find_matches(text)
        if not hits:
            return ComplianceResult(
                original_text=text,
                safe_text=text,
                status="通过",
                hits=[],
            )

        if any(hit.severity == "block" for hit in hits):
            return ComplianceResult(
                original_text=text,
                safe_text="该表述涉及高风险违禁宣称，已拦截，请结合产品实际参数做客观介绍。",
                status="拦截",
                hits=hits,
            )

        parts: list[str] = []
        cursor = 0
        for hit in hits:
            parts.append(text[cursor : hit.start])
            parts.append(hit.replacement)
            cursor = hit.end
        parts.append(text[cursor:])
        rewritten = "".join(parts)

        # 若仍存在残留违禁词（极端组合边界），再执行一轮确定性兜底拦截。
        second_pass = self._matcher.find_matches(rewritten)
        if second_pass:
            status: Literal["通过", "已替换违规词", "拦截"] = "拦截"
            rewritten = "该表述涉及高风险宣传用语，已拦截，请结合产品实际参数做客观介绍。"
        else:
            status = "已替换违规词"

        return ComplianceResult(
            original_text=text,
            safe_text=rewritten,
            status=status,
            hits=hits,
        )

    def check_and_rewrite(self, text: str) -> tuple[str, str, list[str]]:
        """实现 ComplianceGuardrail 协议，返回 (合规文本, 状态, 命中词列表)。"""
        result = self.inspect(text)
        return result.safe_text, result.status, [hit.term for hit in result.hits]

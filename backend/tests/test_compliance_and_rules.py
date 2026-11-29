"""测试广告法违禁词 AC 自动机合规护栏与 YAML 规则/商品配置加载。"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from content_agent.config_loader import (
    load_decision_rules,
    load_products_catalog,
    load_prohibited_words,
)
from content_agent.modules.compliance import RuleComplianceGuardrail


def test_prohibited_words_dictionary_exceeds_requirement() -> None:
    config = load_prohibited_words()
    unique_terms = {item.term for item in config.terms}
    assert len(unique_terms) >= 120

    guardrail = RuleComplianceGuardrail()
    assert guardrail.term_count >= 120


def test_compliance_clean_text_passes() -> None:
    guardrail = RuleComplianceGuardrail()
    text = "这款控油修护精华液添加了水杨酸和烟酰胺，适合油皮日常控油补水。"
    safe_text, status, hits = guardrail.check_and_rewrite(text)
    assert safe_text == text
    assert status == "通过"
    assert hits == []


def test_compliance_longest_match_and_rewrite() -> None:
    guardrail = RuleComplianceGuardrail()
    text = "今天全网最低价，全网第一精华液，绝对有效，三天见效！"
    result = guardrail.inspect(text)

    hit_terms = [hit.term for hit in result.hits]
    assert "全网最低价" in hit_terms
    assert "最低" not in hit_terms
    assert "全网第一" in hit_terms
    assert "绝对有效" in hit_terms
    assert "三天见效" in hit_terms
    assert result.status == "已替换违规词"
    assert "全网最低价" not in result.safe_text
    assert "直播间专属优惠价" in result.safe_text


def test_compliance_blocks_block_severity_terms() -> None:
    guardrail = RuleComplianceGuardrail()
    result = guardrail.inspect("这款产品可以根治皮肤问题")
    assert result.status == "拦截"
    assert [hit.term for hit in result.hits] == ["根治"]
    assert "已拦截" in result.safe_text


def test_compliance_blocks_when_replacement_still_unsafe(tmp_path: Path) -> None:
    custom_yaml = tmp_path / "prohibited.yaml"
    custom_yaml.write_text(
        (
            'version: "1.0"\n'
            "terms:\n"
            '  - { term: "神效", category: "false_promises", '
            'severity: "rewrite", replacement: "神效" }\n'
        ),
        encoding="utf-8",
    )
    guardrail = RuleComplianceGuardrail(config_path=custom_yaml)
    result = guardrail.inspect("这款产品具有神效")
    assert result.status == "拦截"
    assert "已拦截" in result.safe_text


def test_invalid_or_empty_prohibited_yaml_is_rejected(tmp_path: Path) -> None:
    empty_yaml = tmp_path / "empty.yaml"
    empty_yaml.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        RuleComplianceGuardrail(config_path=empty_yaml)

    empty_terms_yaml = tmp_path / "empty_terms.yaml"
    empty_terms_yaml.write_text('version: "1.0"\nterms: []\n', encoding="utf-8")
    with pytest.raises(ValidationError):
        RuleComplianceGuardrail(config_path=empty_terms_yaml)


def test_decision_rules_and_product_catalog_loading(tmp_path: Path) -> None:
    rules = load_decision_rules()
    assert rules.burst_threshold == 3
    assert rules.conflict_policies.stage_promo_vs_high_freq_qa == "merge_qa_then_promo"

    custom_rules_path = tmp_path / "rules.yaml"
    custom_rules_path.write_text(
        'version: "1.0"\nburst_threshold: 5\ncooldown_seconds: 15\n',
        encoding="utf-8",
    )
    override_rules = load_decision_rules(custom_rules_path)
    assert override_rules.burst_threshold == 5
    assert override_rules.cooldown_seconds == 15

    catalog = load_products_catalog()
    sku_ids = {item.sku_id for item in catalog.products}
    assert {"12345", "67890", "24680"}.issubset(sku_ids)
    serum = next(item for item in catalog.products if item.sku_id == "12345")
    assert serum.product_name == "控油修护精华液"
    assert "水杨酸" in serum.ingredient_benefits

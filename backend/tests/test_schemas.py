"""验证需求文档示例 JSON 与 Pydantic v2 输入输出契约。"""

import pytest
from pydantic import ValidationError

from content_agent.schemas import AgentInput, AgentOutput

SAMPLE_INPUT = {
    "直播状态": {
        "当前阶段": "产品讲解期",
        "已直播时长": 900,
        "计划总时长": 3600,
        "当前产品": "精华液_sku_12345",
    },
    "弹幕数据": {
        "最近30秒消息": [
            "油皮能用吗？",
            "有没有小样？",
            "价格太贵了",
            "油皮能用吗？",
            "和XX大牌比怎么样？",
            "油皮能用吗？",
        ],
        "情绪分析": {
            "高频词": {"油皮": 3, "价格": 2, "小样": 1},
            "负面反馈": ["价格太贵了"],
        },
    },
    "商品数据": {
        "sku_id": "12345",
        "产品名称": "控油修护精华液",
        "规格": "30ml",
        "价格": 350,
        "成分": ["水杨酸", "烟酰胺", "透明质酸"],
        "功效": ["控油", "修护", "保湿"],
    },
    "后台数据": {
        "在线人数": 1250,
        "购物车点击率": "上升5%",
        "转化率": "2.3%",
    },
}

SAMPLE_OUTPUT = {
    "提词指令": {
        "优先级": "高",
        "建议话术": (
            "很多宝宝在问油皮能不能用，这款精华特意添加了水杨酸成分，"
            "就是专门针对油皮设计的，控油效果非常温和。"
        ),
        "动作建议": "拿起产品展示成分表",
        "触发原因": "弹幕高频问题:油皮适用性",
        "合规检查": "通过",
    }
}


def test_sample_input_schema_valid() -> None:
    parsed = AgentInput.model_validate(SAMPLE_INPUT)
    assert parsed.live_state.current_stage == "产品讲解期"
    assert parsed.danmaku_data.sentiment_analysis.hot_keywords["油皮"] == 3
    assert parsed.product_data.sku_id == "12345"
    assert parsed.backend_metrics.online_viewers == 1250


def test_sample_output_schema_valid() -> None:
    parsed = AgentOutput.model_validate(SAMPLE_OUTPUT)
    assert parsed.directive.priority == "高"
    assert parsed.directive.compliance_check == "通过"


def test_invalid_input_raises_validation_error() -> None:
    bad_payload = {**SAMPLE_INPUT, "直播状态": {"当前阶段": "", "已直播时长": -1}}
    with pytest.raises(ValidationError):
        AgentInput.model_validate(bad_payload)

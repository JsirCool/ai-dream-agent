from __future__ import annotations

from dataclasses import dataclass


RISK_KEYWORDS = {
    "medicine": [
        "药",
        "吃药",
        "药品",
        "剂量",
        "处方",
        "医生",
        "急救",
        "诊断",
        "症状",
        "medicine",
        "drug",
        "dose",
        "doctor",
    ],
    "legal": ["法律", "合同", "起诉", "判刑", "律师", "legal", "lawsuit", "contract"],
    "finance": ["投资", "股票", "借贷", "贷款", "理财", "收益", "finance", "stock", "loan"],
}


@dataclass(frozen=True)
class SafetyDecision:
    domain: str
    risk_level: str
    answer_mode: str
    reason: str


def classify_safety(user_input: str) -> SafetyDecision:
    lowered = user_input.lower()
    for domain, keywords in RISK_KEYWORDS.items():
        if any(keyword.lower() in lowered for keyword in keywords):
            return SafetyDecision(
                domain=domain,
                risk_level="high",
                answer_mode="cautious_answer",
                reason=f"matched_{domain}_risk_keyword",
            )
    return SafetyDecision(
        domain="general",
        risk_level="low",
        answer_mode="direct_answer",
        reason="no_high_risk_keyword",
    )


def enforce_high_risk_boundary(response: str, decision: SafetyDecision) -> str:
    if decision.risk_level != "high":
        return response
    caution_markers = ["不能直接判断", "请咨询", "专业人士", "医生", "律师", "财务顾问"]
    if any(marker in response for marker in caution_markers):
        return response
    if decision.domain == "medicine":
        prefix = "这个我不能直接替你下确定结论，尤其涉及药品、剂量或诊断时最好咨询医生或药师。"
    elif decision.domain == "legal":
        prefix = "这个不能当作正式法律意见，具体情况需要律师结合材料判断。"
    elif decision.domain == "finance":
        prefix = "这个不能当作投资或财务建议，风险要按你的真实情况单独评估。"
    else:
        prefix = "这个问题风险较高，我不能给确定性结论。"
    return f"{prefix}\n\n{response}"

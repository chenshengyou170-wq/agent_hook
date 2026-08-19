import { explanationFor, riskLabel, sourceLabel, summaryText } from "../activity";
import type { WorkbenchEvent } from "../types";
import { EventShell, RiskPill, SourceBadge } from "./CardPrimitives";
import { Icon, type IconName } from "./Icon";

const iconFor: Record<string, IconName> = {
  user_prompt: "user",
  agent_message: "agent",
  plan: "plan",
  reasoning_summary: "summary",
  approval_request: "attention",
  approval: "step",
  policy_block: "shield",
  user_input_request: "question",
  user_input_response: "reply",
  turn: "step",
  error: "warning",
  warning: "warning",
};

const roleFor: Record<string, string> = {
  user_prompt: "你交给 Agent 的任务",
  agent_message: "Agent 公开回复",
  plan: "Agent 公开计划",
  reasoning_summary: "Agent 公开推理摘要",
  approval_request: "等待你的处理",
  approval: "系统处置",
  policy_block: "安全策略处置",
  user_input_request: "等待你的补充",
  user_input_response: "你的补充",
  turn: "运行状态",
  error: "运行异常",
  warning: "运行提醒",
};

export function ActivityCard({
  event,
  selected,
  onSelect,
  onShowEvidence,
}: {
  event: WorkbenchEvent;
  selected: boolean;
  onSelect: () => void;
  onShowEvidence: () => void;
}) {
  const explanation = explanationFor(event);
  const text = summaryText(event.summary);
  const security = ["approval_request", "approval", "policy_block", "error", "warning"].includes(event.kind);
  return (
    <EventShell event={event} selected={selected} icon={<Icon name={iconFor[event.kind] || "spark"} size={17} />} onSelect={onSelect}>
      <div className="activity-role">{roleFor[event.kind] || "Agent 活动"}</div>
      {text && <div className="message-content">{text}</div>}
      {security && (
        <div className={`security-summary risk-surface-${explanation.risk?.level || "warning"}`}>
          <div><RiskPill level={explanation.risk?.level} /><span>{riskLabel(explanation.risk?.level)}</span></div>
          {(explanation.risk?.reasons || []).map((reason) => <p key={reason}>{reason}</p>)}
          {explanation.result?.summary && <p>{explanation.result.summary}</p>}
        </div>
      )}
      <div className="card-actions compact-actions">
        <SourceBadge source={explanation.sources?.[0] || event.source} />
        <button
          type="button"
          className="text-button"
          onClick={(clickEvent) => {
            clickEvent.stopPropagation();
            onShowEvidence();
          }}
        >{security ? "查看处置依据" : "查看详情"}</button>
      </div>
      {explanation.conservative_fallback && (
        <span className="visually-hidden">解释来源：{sourceLabel("conservative_fallback")}</span>
      )}
    </EventShell>
  );
}

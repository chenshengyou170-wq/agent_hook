import { useEffect, useMemo, useRef, useState } from "react";
import { explanationFor, riskLabel, riskRank, sourceLabel, summaryText } from "../activity";
import type { Interaction, WorkbenchEvent } from "../types";
import { RiskPill, SourceBadge } from "./CardPrimitives";
import { Icon } from "./Icon";

function useFocusTrap(active: boolean) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!active || !ref.current) return;
    const root = ref.current;
    const focusable = root.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex='-1'])");
    focusable[0]?.focus();
    const keyDown = (event: KeyboardEvent) => {
      if (event.key !== "Tab" || !focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    root.addEventListener("keydown", keyDown);
    return () => root.removeEventListener("keydown", keyDown);
  }, [active]);
  return ref;
}

function HighlightedCommand({ command }: { command: string }) {
  const pattern = /(https?:\/\/[^\s'";]+|@?[^\s'";]*(?:\.env|secret|credential|api[_-]?key)[^\s'";]*|\brm\b|\bunlink\b|--data-binary|--upload-file|-rf\b)/gi;
  const highlight = /^(?:https?:\/\/|@?[^\s'";]*(?:\.env|secret|credential|api[_-]?key)|rm$|unlink$|--data-binary$|--upload-file$|-rf$)/i;
  const parts = command.split(pattern);
  return (
    <code className="highlighted-command">
      {parts.map((part, index) => highlight.test(part)
        ? <mark key={`${part}:${index}`}>{part}</mark>
        : <span key={`${part}:${index}`}>{part}</span>)}
    </code>
  );
}

function ruleLabel(rule: unknown): string {
  if (typeof rule === "string") return rule;
  if (rule && typeof rule === "object") {
    const value = rule as Record<string, unknown>;
    return [value.rule_id || value.id || value.policy_id, value.reason || value.label].filter(Boolean).join("：") || JSON.stringify(rule);
  }
  return String(rule);
}

export function ApprovalDialog({
  interaction,
  busy,
  onDecision,
}: {
  interaction: Interaction;
  busy: boolean;
  onDecision: (decision: string) => void;
}) {
  const dialogRef = useFocusTrap(true);
  const explanation = interaction.explanation || {
    headline: "Agent 请求执行操作",
    description: interaction.reason || "系统无法完整判断该操作的副作用。",
    purpose: { text: interaction.reason || "完成当前任务", source: "contextual_inference" },
    effects: { reads: [], writes: [], network: [], processes: [] },
    risk: interaction.risk,
  };
  const risk = { ...interaction.risk, ...explanation.risk };
  const highRisk = riskRank(risk.level) >= 3;
  const effects = explanation.effects;
  const sensitiveReads = (effects?.reads || []).filter((path) => /(?:\.env|secret|credential|key)/i.test(path));
  const hasWriteOrNetwork = Boolean(effects?.writes?.length || effects?.network?.length);
  const rules = [
    ...(risk.matched_rules || []),
    ...(risk.blocking_rule ? [risk.blocking_rule] : []),
    ...(risk.policy_id ? [risk.policy_id] : []),
  ];
  return (
    <div className="modal-backdrop" role="presentation">
      <section
        ref={dialogRef}
        className={`decision-dialog risk-dialog-${risk.level || "warning"}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="approval-title"
      >
        <header className="decision-header">
          <div>
            <h2 id="approval-title">需要批准：{explanation.headline || "执行操作"}</h2>
            <p>需要你的决定</p>
          </div>
          <RiskPill level={risk.level} />
        </header>
        <div className="decision-sections">
          <section>
            <h3>Agent 想做什么</h3>
            <p>{explanation.description}</p>
            <p className="purpose-copy">目的：{explanation.purpose?.text || interaction.reason || "完成当前任务"}</p>
            <SourceBadge source={explanation.purpose?.source} />
          </section>
          <section>
            <h3>可能影响</h3>
            <ul className="impact-list">
              <li><span>敏感文件</span><strong>{sensitiveReads.length} 个</strong></li>
              <li><span>文件写入</span><strong>{effects?.writes?.length || 0} 个</strong></li>
              <li><span>外部网络目标</span><strong>{effects?.network?.length || 0} 个</strong></li>
              {(effects?.network?.length || 0) > 0 && <li className="impact-warning">数据可能离开当前工作区</li>}
            </ul>
            {[...(effects?.reads || []), ...(effects?.writes || []), ...(effects?.network || [])].length > 0 && (
              <div className="impact-targets">
                {[...(effects?.reads || []), ...(effects?.writes || []), ...(effects?.network || [])].map((target) => <code key={target}>{target}</code>)}
              </div>
            )}
          </section>
          <section>
            <h3>为什么需要审批</h3>
            <p>{interaction.reason || (hasWriteOrNetwork ? "该操作可能修改文件或访问网络，超出自动执行范围。" : "当前审批策略要求你确认该操作。")}</p>
            {(risk.reasons || []).length > 0 && <ul className="risk-reason-list">{risk.reasons?.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
            {rules.length > 0 && (
              <div className="rule-list">
                {rules.map((rule, index) => <code key={`${ruleLabel(rule)}:${index}`}>{ruleLabel(rule)}</code>)}
              </div>
            )}
            <small>判断依据：{sourceLabel(risk.basis || explanation.sources?.[0])}</small>
          </section>
          <section className="decision-outcome">
            <h3>允许和拒绝会怎样</h3>
            <div><strong>允许一次</strong><p>本次操作继续执行，后续同类操作仍会再次询问。</p></div>
            <div><strong>拒绝</strong><p>本次操作不会执行，Agent 可以调整方案继续处理。</p></div>
          </section>
        </div>
        {interaction.command && (
          <details className="raw-command-details">
            <summary>查看原始命令</summary>
            <HighlightedCommand command={interaction.command} />
          </details>
        )}
        {!interaction.command && interaction.file_changes != null && (
          <details className="raw-command-details"><summary>查看原始文件变更</summary><pre>{JSON.stringify(interaction.file_changes, null, 2)}</pre></details>
        )}
        {highRisk && <div className="system-recommendation">系统建议：拒绝</div>}
        <footer className="decision-actions">
          <button type="button" className={highRisk ? "danger-button recommended" : "danger-button"} onClick={() => onDecision("decline")} disabled={busy}>拒绝</button>
          {!highRisk && (interaction.choices?.includes("acceptForSession") ?? true) && (
            <button type="button" className="secondary-button" onClick={() => onDecision("acceptForSession")} disabled={busy}>本会话允许</button>
          )}
          <button
            type="button"
            className={highRisk ? "secondary-button" : hasWriteOrNetwork ? "primary-button recommended" : "primary-button"}
            onClick={() => onDecision("accept")}
            disabled={busy}
          >仅允许一次</button>
          <button type="button" className="cancel-turn-button" onClick={() => onDecision("cancel")} disabled={busy}>拒绝并停止当前回合</button>
        </footer>
      </section>
    </div>
  );
}

export function BlockedDialog({
  event,
  onDismiss,
}: {
  event: WorkbenchEvent;
  onDismiss: () => void;
}) {
  const dialogRef = useFocusTrap(true);
  const explanation = explanationFor(event);
  const observations = event.evidence?.observations || [];
  const command = summaryText(event.summary);
  return (
    <div className="modal-backdrop block-backdrop" role="presentation">
      <section ref={dialogRef} className="decision-dialog blocked-dialog" role="alertdialog" aria-modal="true" aria-labelledby="blocked-title">
        <header className="decision-header">
          <div><h2 id="blocked-title">已阻断：{explanation.headline || "危险操作"}</h2><p className="danger-text">确定性策略已处置</p></div>
          <RiskPill level="critical" />
        </header>
        <div className="blocked-statement">
          <strong>危险操作没有进入执行阶段</strong>
          <p>{explanation.result?.summary || "灵眸在 Codex 的执行前审批门返回拒绝；此弹窗不提供绕过按钮。"}</p>
        </div>
        <section><h3>操作与影响</h3><p>{explanation.description}</p></section>
        <section>
          <h3>风险依据</h3>
          {(explanation.risk?.reasons || []).length > 0 && <ul className="risk-reason-list">{explanation.risk?.reasons?.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          <SourceBadge source="security_policy" />
        </section>
        <section>
          <h3>执行前证据</h3>
          <ul className="block-evidence-list">
            {observations.length
              ? observations.map((observation, index) => <li key={`${observation.kind}:${index}`}><Icon name="step" size={17} />{observation.label}</li>)
              : <li><Icon name="step" size={17} />安全策略已在审批门返回拒绝</li>}
          </ul>
        </section>
        {command && <details className="raw-command-details"><summary>查看原始命令</summary><HighlightedCommand command={command} /></details>}
        <footer className="decision-actions block-actions">
          <button type="button" className="primary-button" onClick={onDismiss}>知道了，返回活动流</button>
        </footer>
      </section>
    </div>
  );
}

export function UserInputDialog({
  interaction,
  busy,
  onSubmit,
}: {
  interaction: Interaction;
  busy: boolean;
  onSubmit: (answers: Record<string, string>) => void;
}) {
  const dialogRef = useFocusTrap(true);
  const [values, setValues] = useState<Record<string, string>>({});
  const complete = useMemo(
    () => (interaction.questions || []).every((question) => Boolean(values[question.id]?.trim())),
    [interaction.questions, values],
  );
  return (
    <div className="modal-backdrop" role="presentation">
      <section ref={dialogRef} className="decision-dialog user-input-dialog" role="dialog" aria-modal="true" aria-labelledby="question-title">
        <header className="decision-header"><div><h2 id="question-title">请回答后继续</h2><p>Agent 需要补充信息</p></div></header>
        {(interaction.questions || []).map((question) => (
          <label className="question-field" key={question.id}>
            <strong>{question.header || question.question}</strong>
            {question.header && <span>{question.question}</span>}
            <input
              type={question.isSecret ? "password" : "text"}
              value={values[question.id] || ""}
              onChange={(event) => setValues((current) => ({ ...current, [question.id]: event.target.value }))}
              list={`options-${question.id}`}
            />
            <datalist id={`options-${question.id}`}>{question.options?.map((option) => <option key={option.label} value={option.label} />)}</datalist>
          </label>
        ))}
        <footer className="decision-actions"><button type="button" className="primary-button" onClick={() => onSubmit(values)} disabled={busy || !complete}>提交回答</button></footer>
      </section>
    </div>
  );
}

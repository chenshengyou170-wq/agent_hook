import { useMemo, useState } from "react";
import { explanationFor } from "../activity";
import type { PolicyCatalog, PolicyCatalogEntry, WorkbenchEvent } from "../types";
import { Icon } from "./Icon";

const levelLabel: Record<string, string> = {
  notice: "提示",
  warning: "警告",
  high: "高风险",
  critical: "严重",
};

function eventRuleIds(event: WorkbenchEvent): string[] {
  const risk = explanationFor(event).risk;
  const ids = new Set<string>();
  if (risk?.blocking_rule) ids.add(risk.blocking_rule);
  for (const value of risk?.matched_rules || []) {
    if (typeof value === "string") ids.add(value);
    if (value && typeof value === "object" && "id" in value) ids.add(String(value.id));
  }
  for (const observation of event.evidence?.observations || []) {
    if (observation.blocking_rule) ids.add(observation.blocking_rule);
    for (const value of observation.matched_rules || []) {
      if (typeof value === "string") ids.add(value);
      if (value && typeof value === "object" && "id" in value) ids.add(String(value.id));
    }
  }
  return [...ids];
}

export function PolicyCenter({ catalog, events }: { catalog: PolicyCatalog | null; events: WorkbenchEvent[] }) {
  const [activeGroup, setActiveGroup] = useState("all");
  const [search, setSearch] = useState("");
  const hits = useMemo(() => {
    const result = new Map<string, number>();
    for (const event of events) {
      for (const id of eventRuleIds(event)) result.set(id, (result.get(id) || 0) + 1);
    }
    return result;
  }, [events]);
  const groups = catalog?.groups || [];
  const visibleGroups = groups
    .filter((group) => activeGroup === "all" || group.id === activeGroup)
    .map((group) => ({
      ...group,
      policies: group.policies.filter((policy) => {
        const needle = search.trim().toLocaleLowerCase();
        return !needle || `${policy.id} ${policy.name} ${policy.action}`.toLocaleLowerCase().includes(needle);
      }),
    }))
    .filter((group) => group.policies.length > 0);
  const shown = visibleGroups.reduce((total, group) => total + group.policies.length, 0);

  return (
    <main className="policy-center">
      <header className="policy-center-header">
        <div><h1>策略中心</h1><p>查看灵眸已加载的保护规则、处置方式和本次运行命中情况。</p></div>
        <div className="policy-health"><span><Icon name="shield" size={20} /></span><div><strong>{catalog ? `${catalog.total} 项策略已加载` : "正在读取策略"}</strong><small>只展示说明，不向页面暴露检测匹配细节</small></div></div>
      </header>

      <section className="policy-toolbar" aria-label="策略筛选">
        <div className="policy-tabs" role="tablist" aria-label="策略分组">
          <button type="button" role="tab" aria-selected={activeGroup === "all"} className={activeGroup === "all" ? "active" : ""} onClick={() => setActiveGroup("all")}>全部 <em>{catalog?.total || 0}</em></button>
          {groups.map((group) => (
            <button type="button" role="tab" key={group.id} aria-selected={activeGroup === group.id} className={activeGroup === group.id ? "active" : ""} onClick={() => setActiveGroup(group.id)}>{group.name} <em>{group.policies.length}</em></button>
          ))}
        </div>
        <label className="policy-search"><span className="visually-hidden">搜索策略</span><Icon name="search" size={17} /><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索策略编号、名称或处置" /></label>
      </section>

      <div className="policy-content">
        {!catalog && <div className="policy-loading"><span /><strong>正在读取本机策略包…</strong></div>}
        {catalog && !shown && <div className="policy-empty"><Icon name="search" size={24} /><strong>没有匹配的策略</strong><p>换一个关键词或分组后再试。</p></div>}
        {visibleGroups.map((group) => (
          <section className="policy-group" key={group.id} aria-labelledby={`policy-group-${group.id}`}>
            <header><div><h2 id={`policy-group-${group.id}`}>{group.name}</h2><p>{group.description}</p></div><span>{group.policies.length} 项启用</span></header>
            <div className="policy-table" role="table" aria-label={`${group.name}策略列表`}>
              <div className="policy-table-head" role="row"><span role="columnheader">策略</span><span role="columnheader">风险等级</span><span role="columnheader">系统处置</span><span role="columnheader">本次运行</span></div>
              {group.policies.map((policy: PolicyCatalogEntry) => (
                <div className="policy-row" role="row" key={policy.id}>
                  <span className="policy-identity" role="cell"><code>{policy.id}</code><strong>{policy.name}</strong></span>
                  <span role="cell"><em className={`policy-level level-${policy.risk_level}`}>{levelLabel[policy.risk_level] || policy.risk_level}</em></span>
                  <span className="policy-action" role="cell">{policy.action}</span>
                  <span className="policy-hit" role="cell">{hits.get(policy.id) ? <strong>{hits.get(policy.id)} 次命中</strong> : <small>未命中</small>}</span>
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>
    </main>
  );
}

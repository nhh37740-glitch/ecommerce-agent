const PLANNED_MODULES = [
  { name: "直播内容结构引擎", status: "M1.3 待实现" },
  { name: "内容合规约束模块", status: "M1.2 待实现" },
  { name: "商品成交卖点拆解", status: "M1.3 待实现" },
  { name: "互动理解与内容调整", status: "M1.3 待实现" },
  { name: "决策融合中枢与提词", status: "M1.3 待实现" },
];

export default function App() {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <header className="border-b border-slate-800 px-6 py-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            ContentAgent 直播电商智能提词工作台
          </h1>
          <p className="text-xs text-slate-400">
            M1.1 架构骨架预览 · 原生 Python asyncio DAG + FastMCP + Guardrails + React
          </p>
        </div>
        <span className="rounded-full border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs text-amber-300">
          骨架预览阶段（业务模块待接入）
        </span>
      </header>

      <main className="flex-1 grid grid-cols-1 lg:grid-cols-3 gap-4 p-6">
        <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 flex flex-col gap-3">
          <h2 className="text-sm font-medium text-sky-300">1. 直播间模拟输入区</h2>
          <p className="text-xs text-slate-400 leading-relaxed">
            后续将支持注入直播阶段、30 秒弹幕流、商品参数与后台转化指标，并一键触发多场景联调。
          </p>
          <div className="rounded-lg border border-dashed border-slate-700 p-3 text-xs text-slate-400">
            示例输入契约已通过 Pydantic v2 校验：直播状态 / 弹幕数据 / 商品数据 / 后台数据
          </div>
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 flex flex-col gap-3">
          <h2 className="text-sm font-medium text-violet-300">2. 五模块 DAG Trace 与合规透视</h2>
          <ul className="space-y-2 text-xs">
            {PLANNED_MODULES.map((item) => (
              <li
                key={item.name}
                className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
              >
                <span>{item.name}</span>
                <span className="text-slate-400">{item.status}</span>
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-xl border border-emerald-500/30 bg-slate-900/80 p-4 flex flex-col gap-3">
          <h2 className="text-sm font-medium text-emerald-300">3. 主播大屏提词器</h2>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-4 flex-1 flex flex-col justify-between gap-4">
            <div className="space-y-2">
              <span className="inline-block rounded bg-emerald-500/20 px-2 py-0.5 text-xs text-emerald-300">
                等待后端决策接口接入（M1.4）
              </span>
              <p className="text-base font-medium leading-relaxed text-slate-200">
                提词建议话术、动作建议、触发原因与广告法合规状态将在此实时大字号滚动呈现。
              </p>
            </div>
            <div className="text-xs text-slate-500">
              当前已就绪接口：GET /health · FastMCP get_agent_capabilities
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

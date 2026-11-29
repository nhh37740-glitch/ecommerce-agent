import { useCallback, useEffect, useState } from "react";

import {
  type AgentInput,
  type ComplianceCheckResponse,
  type DecisionResult,
  type DemoScenario,
  type HealthStatus,
  type StreamStepEvent,
  type TeleprompterDirective,
  checkCompliance,
  extractDirective,
  fetchHealth,
  fetchScenarios,
  runDecision,
  streamDecision,
} from "./api.ts";

const FALLBACK_INPUT: AgentInput = {
  直播状态: {
    当前阶段: "产品讲解期",
    已直播时长: 900,
    计划总时长: 3600,
    当前产品: "精华液_sku_12345",
  },
  弹幕数据: {
    最近30秒消息: [
      "油皮能用吗？",
      "有没有小样？",
      "价格太贵了",
      "油皮能用吗？",
      "和XX大牌比怎么样？",
      "油皮能用吗？",
    ],
    情绪分析: {
      高频词: { 油皮: 3, 价格: 2, 小样: 1 },
      负面反馈: ["价格太贵了"],
    },
  },
  商品数据: {
    sku_id: "12345",
    产品名称: "控油修护精华液",
    规格: "30ml",
    价格: 350,
    成分: ["水杨酸", "烟酰胺", "透明质酸"],
    功效: ["控油", "修护", "保湿"],
  },
  后台数据: {
    在线人数: 1250,
    购物车点击率: "上升5%",
    转化率: "2.3%",
  },
};

const QUICK_DANMAKU = [
  "油皮能用吗？",
  "价格太贵了",
  "有没有小样？",
  "和XX大牌比怎么样？",
  "怎么下单有赠品吗？",
  "敏感肌能用吗？",
];

const STAGES = ["开场引流期", "产品讲解期", "痛点答疑期", "福利促单期", "尾声复盘期"];

interface HistoryItem {
  runId: string;
  directive: TeleprompterDirective;
  spoken: boolean;
}

const PRIORITY_STYLE: Record<TeleprompterDirective["优先级"], string> = {
  高: "border-rose-500/60 bg-rose-500/15 text-rose-300",
  中: "border-amber-500/60 bg-amber-500/15 text-amber-300",
  低: "border-slate-600 bg-slate-800 text-slate-300",
};

const COMPLIANCE_STYLE: Record<TeleprompterDirective["合规检查"], string> = {
  通过: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  已替换违规词: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  拦截: "bg-rose-500/20 text-rose-300 border-rose-500/40",
};

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [activeScenarioId, setActiveScenarioId] = useState<string>("oily_skin_burst");
  const [payload, setPayload] = useState<AgentInput>(FALLBACK_INPUT);
  const [customDanmaku, setCustomDanmaku] = useState("");
  const [sessionId, setSessionId] = useState("live-room-01");
  const [bypassCache, setBypassCache] = useState(false);
  const [showJson, setShowJson] = useState(false);

  const [steps, setSteps] = useState<StreamStepEvent[]>([]);
  const [result, setResult] = useState<DecisionResult | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [complianceText, setComplianceText] = useState(
    "这款精华全网最低价，纯天然无添加，100%有效解决油皮出油！",
  );
  const [complianceRes, setComplianceRes] = useState<ComplianceCheckResponse | null>(null);

  useEffect(() => {
    void fetchHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
    void fetchScenarios()
      .then((list) => {
        setScenarios(list);
        if (list.length > 0) {
          setActiveScenarioId(list[0].id);
          setPayload(list[0].payload);
          if (list[0].sample_unsafe_draft) {
            setComplianceText(list[0].sample_unsafe_draft);
          }
        }
      })
      .catch(() => {
        /* 后端未启动时保留默认输入，在用户触发请求时提示 */
      });
  }, []);

  const selectScenario = useCallback((scenario: DemoScenario) => {
    setActiveScenarioId(scenario.id);
    setPayload(scenario.payload);
    if (scenario.sample_unsafe_draft) {
      setComplianceText(scenario.sample_unsafe_draft);
    }
    setErrorMsg(null);
  }, []);

  const pushHistory = useCallback((res: DecisionResult) => {
    const directive = extractDirective(res);
    setHistory((prev) => [{ runId: res.trace.run_id, directive, spoken: false }, ...prev].slice(0, 6));
  }, []);

  const handleRunStream = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    setSteps([]);
    try {
      await streamDecision(payload, {
        sessionId,
        bypassCache,
        onStep: (ev) => setSteps((prev) => [...prev, ev]),
        onResult: (res) => {
          setResult(res);
          pushHistory(res);
        },
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "流式决策调用失败");
    } finally {
      setLoading(false);
    }
  }, [payload, sessionId, bypassCache, pushHistory]);

  const handleRunOnce = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    setSteps([]);
    try {
      const res = await runDecision(payload, { sessionId, bypassCache });
      setResult(res);
      pushHistory(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "决策接口调用失败");
    } finally {
      setLoading(false);
    }
  }, [payload, sessionId, bypassCache, pushHistory]);

  const handleComplianceTest = useCallback(async () => {
    setErrorMsg(null);
    try {
      const res = await checkCompliance(complianceText);
      setComplianceRes(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "合规检测接口调用失败");
    }
  }, [complianceText]);

  const addDanmaku = (msg: string) => {
    const clean = msg.trim();
    if (!clean) return;
    setPayload((prev) => {
      const nextMsgs = [...prev.弹幕数据.最近30秒消息, clean];
      const nextHot = { ...prev.弹幕数据.情绪分析.高频词 };
      if (clean.includes("油皮")) nextHot["油皮"] = (nextHot["油皮"] ?? 0) + 1;
      if (clean.includes("贵") || clean.includes("价格")) {
        nextHot["价格"] = (nextHot["价格"] ?? 0) + 1;
      }
      if (clean.includes("小样")) nextHot["小样"] = (nextHot["小样"] ?? 0) + 1;
      return {
        ...prev,
        弹幕数据: {
          最近30秒消息: nextMsgs,
          情绪分析: {
            高频词: nextHot,
            负面反馈:
              clean.includes("贵") && !prev.弹幕数据.情绪分析.负面反馈.includes(clean)
                ? [...prev.弹幕数据.情绪分析.负面反馈, clean]
                : prev.弹幕数据.情绪分析.负面反馈,
          },
        },
      };
    });
  };

  useEffect(() => {
    const onKeyDown = (ev: KeyboardEvent) => {
      const target = ev.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (ev.key >= "1" && ev.key <= "5") {
        const idx = Number(ev.key) - 1;
        if (scenarios[idx]) {
          selectScenario(scenarios[idx]);
        }
      } else if (ev.code === "Space" && history.length > 0) {
        ev.preventDefault();
        setHistory((prev) =>
          prev.map((item, idx) => (idx === 0 ? { ...item, spoken: !item.spoken } : item)),
        );
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [scenarios, selectScenario, history.length]);

  const directive = result ? extractDirective(result) : null;
  const maxDuration = Math.max(
    1,
    ...(result?.trace.spans.map((s) => s.duration_ms) ?? steps.map((s) => s.duration_ms)),
  );

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      <header className="border-b border-slate-800 px-6 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">
            ContentAgent 直播电商智能提词工作台
          </h1>
          <p className="text-xs text-slate-400">
            原生 Python asyncio DAG · Context Engineering · Skills 渐进加载 · FastMCP · Aho-Corasick 护栏
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span
            className={`rounded-full border px-3 py-1 ${
              health
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                : "border-rose-500/40 bg-rose-500/10 text-rose-300"
            }`}
          >
            {health
              ? `后端就绪 · ${health.storage_mode} · 词库 ${health.prohibited_word_count} 词`
              : "未连接后端（请启动 uvicorn）"}
          </span>
          <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1 text-slate-300">
            快捷键：1-5 切换场景 · Space 标记已口播
          </span>
        </div>
      </header>

      {errorMsg && (
        <div className="mx-6 mt-4 rounded-lg border border-rose-500/50 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
          {errorMsg}
        </div>
      )}

      <main className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 p-5">
        {/* 左栏：直播间模拟输入台 */}
        <section className="lg:col-span-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4 flex flex-col gap-3.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-sky-300">1. 直播间模拟输入台</h2>
            <button
              type="button"
              onClick={() => setShowJson((v) => !v)}
              className="text-xs text-slate-400 hover:text-slate-200 underline"
            >
              {showJson ? "返回表单" : "查看 JSON"}
            </button>
          </div>

          <div className="flex flex-col gap-1.5">
            <span className="text-xs text-slate-400">一键预设场景：</span>
            <div className="grid grid-cols-1 gap-1.5">
              {scenarios.map((sc) => (
                <button
                  key={sc.id}
                  type="button"
                  onClick={() => selectScenario(sc)}
                  className={`text-left rounded-lg border px-3 py-2 text-xs transition ${
                    activeScenarioId === sc.id
                      ? "border-sky-500/70 bg-sky-500/15 text-sky-100"
                      : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700"
                  }`}
                >
                  <div className="font-medium">{sc.name}</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">{sc.description}</div>
                </button>
              ))}
            </div>
          </div>

          {showJson ? (
            <pre className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-[11px] text-slate-300 overflow-auto max-h-80">
              {JSON.stringify(payload, null, 2)}
            </pre>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <label className="flex flex-col gap-1">
                  <span className="text-slate-400">当前阶段</span>
                  <select
                    value={payload.直播状态.当前阶段}
                    onChange={(e) =>
                      setPayload((p) => ({
                        ...p,
                        直播状态: { ...p.直播状态, 当前阶段: e.target.value },
                      }))
                    }
                    className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-200"
                  >
                    {STAGES.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-slate-400">
                    进度 ({payload.直播状态.已直播时长}s / {payload.直播状态.计划总时长}s)
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={payload.直播状态.计划总时长}
                    step={60}
                    value={payload.直播状态.已直播时长}
                    onChange={(e) =>
                      setPayload((p) => ({
                        ...p,
                        直播状态: { ...p.直播状态, 已直播时长: Number(e.target.value) },
                      }))
                    }
                    className="mt-2 accent-sky-400"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-slate-400">转化率</span>
                  <input
                    value={payload.后台数据.转化率}
                    onChange={(e) =>
                      setPayload((p) => ({
                        ...p,
                        后台数据: { ...p.后台数据, 转化率: e.target.value },
                      }))
                    }
                    className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-200"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-slate-400">会话 ID（冷却隔离）</span>
                  <input
                    value={sessionId}
                    onChange={(e) => setSessionId(e.target.value)}
                    className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-200"
                  />
                </label>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-400">
                    30s 弹幕池（{payload.弹幕数据.最近30秒消息.length} 条）
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setPayload((p) => ({
                        ...p,
                        弹幕数据: {
                          最近30秒消息: [],
                          情绪分析: { 高频词: {}, 负面反馈: [] },
                        },
                      }))
                    }
                    className="text-[11px] text-rose-300 hover:underline"
                  >
                    清空弹幕
                  </button>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {QUICK_DANMAKU.map((msg) => (
                    <button
                      key={msg}
                      type="button"
                      onClick={() => addDanmaku(msg)}
                      className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-300 hover:border-sky-500"
                    >
                      + {msg}
                    </button>
                  ))}
                </div>
                <div className="flex gap-1.5">
                  <input
                    value={customDanmaku}
                    onChange={(e) => setCustomDanmaku(e.target.value)}
                    placeholder="输入自定义弹幕..."
                    className="flex-1 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      addDanmaku(customDanmaku);
                      setCustomDanmaku("");
                    }}
                    className="rounded-md bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
                  >
                    注入
                  </button>
                </div>
              </div>
            </>
          )}

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={bypassCache}
              onChange={(e) => setBypassCache(e.target.checked)}
              className="accent-sky-400"
            />
            绕过语义缓存（强制重跑完整 DAG）
          </label>

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              disabled={loading}
              onClick={() => void handleRunStream()}
              className="rounded-lg bg-sky-500 px-3 py-2 text-xs font-medium text-slate-950 hover:bg-sky-400 disabled:opacity-50"
            >
              {loading ? "推演中..." : "SSE 流式推演"}
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => void handleRunOnce()}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
            >
              单次 REST 决策
            </button>
          </div>

          <div className="border-t border-slate-800 pt-3 space-y-2">
            <div className="text-xs font-medium text-amber-300">违禁词护栏即时测试</div>
            <textarea
              rows={2}
              value={complianceText}
              onChange={(e) => setComplianceText(e.target.value)}
              className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-xs text-slate-200"
            />
            <button
              type="button"
              onClick={() => void handleComplianceTest()}
              className="w-full rounded-md border border-amber-500/40 bg-amber-500/10 py-1.5 text-xs text-amber-200 hover:bg-amber-500/20"
            >
              运行 Aho-Corasick 违禁词检测
            </button>
            {complianceRes && (
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">判定状态：</span>
                  <span className="text-amber-300 font-medium">{complianceRes.status}</span>
                </div>
                <div className="text-emerald-300">安全输出：{complianceRes.safe_text}</div>
                {complianceRes.hits.length > 0 && (
                  <div className="text-[11px] text-slate-400">
                    命中词：
                    {complianceRes.hits.map((h) => `${h.term}→${h.replacement}`).join("，")}
                  </div>
                )}
              </div>
            )}
          </div>
        </section>

        {/* 中栏：原生 DAG Trace、Skills 与冲突透视 */}
        <section className="lg:col-span-4 rounded-xl border border-slate-800 bg-slate-900/60 p-4 flex flex-col gap-3.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-violet-300">2. 原生 DAG Trace 与裁决透视</h2>
            {result && (
              <span className="text-[11px] text-slate-400 font-mono">
                {result.trace.run_id.slice(0, 10)}
              </span>
            )}
          </div>

          {result ? (
            <>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2">
                  <div className="text-slate-400 text-[11px]">语义缓存</div>
                  <div className="font-medium mt-0.5">
                    {result.trace.cache_hit ? "HIT 命中" : "MISS 未命中"}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2">
                  <div className="text-slate-400 text-[11px]">节省 Token</div>
                  <div className="font-medium text-emerald-300 mt-0.5">
                    -{result.debug.tokens_saved}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-2">
                  <div className="text-slate-400 text-[11px]">弹幕压缩</div>
                  <div className="font-medium mt-0.5">
                    {result.debug.raw_danmaku_count} → {result.debug.unique_danmaku_count} 条
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs space-y-1.5">
                <div className="text-slate-400">渐进加载 Skills：</div>
                <div className="flex flex-wrap gap-1.5">
                  {result.trace.loaded_skills.length > 0 ? (
                    result.trace.loaded_skills.map((skill) => (
                      <span
                        key={skill}
                        className="rounded-full border border-violet-500/40 bg-violet-500/15 px-2.5 py-0.5 text-[11px] text-violet-200"
                      >
                        {skill}
                      </span>
                    ))
                  ) : (
                    <span className="text-slate-500">缓存命中，跳过 Skill 加载</span>
                  )}
                </div>
              </div>

              {result.debug.conflict_detected && (
                <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs space-y-1">
                  <div className="font-medium text-amber-300">检测到模块冲突并已裁决</div>
                  <div className="text-amber-100/90">{result.debug.conflict_detail}</div>
                </div>
              )}

              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs space-y-2">
                <div className="text-slate-400">DAG 节点耗时瀑布流</div>
                {result.trace.spans.map((span, idx) => (
                  <div key={`${span.node}-${idx}`} className="space-y-1">
                    <div className="flex justify-between text-[11px]">
                      <span className="font-mono text-slate-200">{span.node}</span>
                      <span className="text-slate-400">
                        {span.duration_ms.toFixed(3)} ms · {span.status}
                      </span>
                    </div>
                    <div className="h-1.5 rounded bg-slate-800 overflow-hidden">
                      <div
                        className={`h-full ${
                          span.status === "fallback" ? "bg-amber-400" : "bg-violet-400"
                        }`}
                        style={{
                          width: `${Math.max(6, Math.min(100, (span.duration_ms / maxDuration) * 100))}%`,
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>

              {Object.keys(result.debug.scores).length > 0 && (
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs space-y-1.5">
                  <div className="text-slate-400">多源融合打分明细</div>
                  <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                    {Object.entries(result.debug.scores).map(([k, v]) => (
                      <div key={k} className="flex justify-between rounded bg-slate-900 px-2 py-1">
                        <span className="text-slate-400">{k}</span>
                        <span className="font-mono text-slate-200">{v}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : steps.length > 0 ? (
            <div className="space-y-2 text-xs">
              <div className="text-slate-400">实时 SSE 推演步骤：</div>
              {steps.map((st, idx) => (
                <div
                  key={`${st.node}-${idx}`}
                  className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2"
                >
                  <div className="font-mono text-violet-300">{st.node}</div>
                  <div className="text-slate-400 mt-0.5">{st.detail}</div>
                </div>
              ))}
            </div>
          ) : (
            <div className="flex-1 rounded-lg border border-dashed border-slate-800 flex items-center justify-center p-6 text-center text-xs text-slate-500">
              点击左侧「SSE 流式推演」或「单次 REST 决策」，实时查看 Context 压缩、Skills 渐进加载与 DAG 节点耗时。
            </div>
          )}
        </section>

        {/* 右栏：主播大屏提词器 */}
        <section className="lg:col-span-4 rounded-xl border border-emerald-500/30 bg-slate-900/80 p-4 flex flex-col gap-3.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium text-emerald-300">3. 主播大屏提词器</h2>
            {directive && (
              <span
                className={`rounded-full border px-2.5 py-0.5 text-xs ${
                  COMPLIANCE_STYLE[directive.合规检查]
                }`}
              >
                合规：{directive.合规检查}
              </span>
            )}
          </div>

          {directive ? (
            <div className="rounded-xl border border-slate-800 bg-slate-950 p-5 flex flex-col gap-4">
              <div className="flex items-center justify-between">
                <span
                  className={`rounded-md border px-2.5 py-1 text-xs font-semibold ${
                    PRIORITY_STYLE[directive.优先级]
                  }`}
                >
                  优先级：{directive.优先级}
                </span>
                <span className="text-xs text-slate-400">{directive.触发原因}</span>
              </div>

              <div className="text-xl font-semibold leading-relaxed text-slate-50">
                {directive.建议话术}
              </div>

              <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-sm text-emerald-200">
                动作建议：{directive.动作建议}
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-800 bg-slate-950/60 p-8 text-center text-sm text-slate-500">
              等待生成提词指令……
            </div>
          )}

          <div className="flex-1 rounded-xl border border-slate-800 bg-slate-950/70 p-3 flex flex-col gap-2">
            <div className="text-xs text-slate-400">最近提词记录（按 Space 标记最新一条已口播）</div>
            {history.length === 0 ? (
              <div className="text-xs text-slate-600 py-4 text-center">暂无历史记录</div>
            ) : (
              <ul className="space-y-2 overflow-auto max-h-64">
                {history.map((item, idx) => (
                  <li
                    key={`${item.runId}-${idx}`}
                    onClick={() =>
                      setHistory((prev) =>
                        prev.map((row, rIdx) =>
                          rIdx === idx ? { ...row, spoken: !row.spoken } : row,
                        ),
                      )
                    }
                    className={`cursor-pointer rounded-lg border px-3 py-2 text-xs transition ${
                      item.spoken
                        ? "border-slate-800 bg-slate-900/40 text-slate-500 line-through"
                        : "border-slate-800 bg-slate-900 text-slate-200 hover:border-slate-700"
                    }`}
                  >
                    <div className="flex justify-between text-[11px] mb-1">
                      <span>[{item.directive.优先级}] {item.directive.触发原因}</span>
                      <span>{item.spoken ? "已口播" : "待播"}</span>
                    </div>
                    <div className="line-clamp-2">{item.directive.建议话术}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}

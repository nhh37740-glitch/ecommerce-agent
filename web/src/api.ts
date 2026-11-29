export interface AgentInput {
  直播状态: {
    当前阶段: string;
    已直播时长: number;
    计划总时长: number;
    当前产品: string;
  };
  弹幕数据: {
    最近30秒消息: string[];
    情绪分析: {
      高频词: Record<string, number>;
      负面反馈: string[];
    };
  };
  商品数据: {
    sku_id: string;
    产品名称: string;
    规格: string;
    价格: number;
    成分: string[];
    功效: string[];
  };
  后台数据: {
    在线人数: number;
    购物车点击率: string;
    转化率: string;
  };
}

export interface TeleprompterDirective {
  优先级: "高" | "中" | "低";
  建议话术: string;
  动作建议: string;
  触发原因: string;
  合规检查: "通过" | "已替换违规词" | "拦截";
}

export interface TraceSpan {
  node: string;
  duration_ms: number;
  status: "ok" | "fallback" | "error";
  detail: string;
}

export interface DecisionTrace {
  run_id: string;
  cache_hit: boolean;
  loaded_skills: string[];
  spans: TraceSpan[];
}

export interface DecisionDebug {
  storage_mode: string;
  llm_provider: string;
  llm_model?: string;
  llm_fallback_used?: boolean;
  context_summary: string;
  raw_danmaku_count: number;
  unique_danmaku_count: number;
  tokens_loaded: number;
  tokens_saved: number;
  cooldown_suppressed: boolean;
  conflict_detected: boolean;
  conflict_detail: string;
  scores: Record<string, number>;
  compliance_hits: string[];
  draft_before_compliance: string;
}

export interface DecisionResult {
  提词指令: TeleprompterDirective;
  output?: {
    提词指令: TeleprompterDirective;
  };
  trace: DecisionTrace;
  debug: DecisionDebug;
}

export interface DemoScenario {
  id: string;
  name: string;
  description: string;
  payload: AgentInput;
  sample_unsafe_draft: string;
}

export interface HealthStatus {
  status: string;
  service: string;
  version: string;
  storage_mode: string;
  llm_provider: string;
  llm_model?: string;
  prohibited_word_count: number;
}

export interface ComplianceCheckResponse {
  original_text: string;
  safe_text: string;
  status: "通过" | "已替换违规词" | "拦截";
  hits: Array<{
    term: string;
    category: string;
    severity: string;
    replacement: string;
  }>;
}

export interface StreamStepEvent {
  event: "step";
  run_id: string;
  node: string;
  detail: string;
  duration_ms: number;
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? "";

function buildUrl(path: string): string {
  return API_BASE ? `${API_BASE}${path}` : path;
}

export function extractDirective(result: DecisionResult): TeleprompterDirective {
  if (result.output?.提词指令) {
    return result.output.提词指令;
  }
  return result.提词指令;
}

export async function fetchHealth(): Promise<HealthStatus> {
  const res = await fetch(buildUrl("/health"));
  if (!res.ok) {
    throw new Error(`健康检查失败 (${res.status})`);
  }
  return (await res.json()) as HealthStatus;
}

export async function fetchScenarios(): Promise<DemoScenario[]> {
  const res = await fetch(buildUrl("/api/v1/scenarios"));
  if (!res.ok) {
    throw new Error(`加载演示场景失败 (${res.status})`);
  }
  return (await res.json()) as DemoScenario[];
}

export async function runDecision(
  payload: AgentInput,
  options: { sessionId: string; bypassCache: boolean },
): Promise<DecisionResult> {
  const query = new URLSearchParams({
    session_id: options.sessionId,
    bypass_cache: String(options.bypassCache),
  });
  const res = await fetch(buildUrl(`/api/v1/decide?${query.toString()}`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`决策请求失败 (${res.status})`);
  }
  return (await res.json()) as DecisionResult;
}

export async function checkCompliance(text: string): Promise<ComplianceCheckResponse> {
  const res = await fetch(buildUrl("/api/v1/compliance/check"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) {
    throw new Error(`合规校验失败 (${res.status})`);
  }
  return (await res.json()) as ComplianceCheckResponse;
}

export async function streamDecision(
  payload: AgentInput,
  options: {
    sessionId: string;
    bypassCache: boolean;
    onStep: (step: StreamStepEvent) => void;
    onResult: (result: DecisionResult) => void;
  },
): Promise<void> {
  const query = new URLSearchParams({
    session_id: options.sessionId,
    bypass_cache: String(options.bypassCache),
  });
  const res = await fetch(buildUrl(`/api/v1/decide/stream?${query.toString()}`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.body) {
    throw new Error(`流式决策连接失败 (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processBlock = (rawBlock: string) => {
    const lines = rawBlock.split(/\r?\n/);
    let eventName = "step";
    const dataParts: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataParts.push(line.slice(5).trim());
      }
    }
    if (dataParts.length === 0) return;
    const parsed = JSON.parse(dataParts.join("\n")) as Record<string, unknown>;
    if (eventName === "result") {
      options.onResult(parsed.data as DecisionResult);
    } else if (eventName === "step") {
      options.onStep(parsed as unknown as StreamStepEvent);
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split(/\r?\n\r?\n/);
    buffer = chunks.pop() ?? "";
    for (const chunk of chunks) {
      if (chunk.trim()) {
        processBlock(chunk);
      }
    }
  }
  if (buffer.trim()) {
    processBlock(buffer);
  }
}

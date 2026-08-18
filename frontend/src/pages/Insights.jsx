import { useEffect, useState, useCallback } from 'react';
import {
  Activity, AlertTriangle, Brain, CheckCircle2, ClipboardList,
  Gauge, RefreshCw, ShieldAlert, Sparkles, TrendingDown,
  TrendingUp, Minus, BarChart3, Target, Zap,
} from 'lucide-react';
import { insightsApi, aiApi, projectsApi } from '../api/client';

const defaultStats = {
  backlog_count: 0,
  in_progress_count: 0,
  done_count: 0,
  validation_pending_count: 0,
  validation_failure_count: 0,
  release_risk_count: 0,
};

const severityColors = {
  critical: 'text-red-700 bg-red-50 border-red-200',
  high: 'text-orange-700 bg-orange-50 border-orange-200',
  medium: 'text-amber-700 bg-amber-50 border-amber-200',
  low: 'text-blue-700 bg-blue-50 border-blue-200',
};

const statusBadge = {
  healthy: 'text-emerald-700 bg-emerald-50',
  warning: 'text-amber-700 bg-amber-50',
  critical: 'text-red-700 bg-red-50',
};

const trendIcon = {
  improving: TrendingUp,
  stable: Minus,
  declining: TrendingDown,
};

const STATUS_LABELS = { healthy: '健康', warning: '警告', critical: '危险' };
const STATUS_ICONS = { healthy: CheckCircle2, warning: Zap, critical: AlertTriangle };
const RISK_LEVEL_STYLE = {
  high: 'bg-red-100 text-red-700',
  medium: 'bg-amber-100 text-amber-700',
  low: 'bg-emerald-100 text-emerald-700',
};
const RISK_LEVEL_LABELS = { high: '高风险', medium: '中风险', low: '低风险' };
const TREND_STYLE = {
  worsening: 'bg-red-100 text-red-700',
  improving: 'bg-emerald-100 text-emerald-700',
  stable: 'bg-gray-100 text-gray-600',
};
const TREND_LABELS = { worsening: '恶化中', improving: '改善中', stable: '稳定' };
const TIME_LABELS = { immediate: '需立即处理', this_sprint: '本Sprint内', next_sprint: '下Sprint' };
const SEVERITY_LABELS = { high: '高', medium: '中', low: '低' };
const DIRECTION_BADGE_STYLE = {
  improving: 'bg-emerald-50 text-emerald-700',
  declining: 'bg-red-50 text-red-700',
  stable: 'bg-gray-50 text-gray-600',
};
const DIRECTION_LABELS = { improving: '改善', declining: '恶化', stable: '稳定' };
const DIRECTION_ICON_COLOR = { improving: 'text-emerald-600', declining: 'text-red-600', stable: 'text-gray-400' };
const MOMENTUM_ICON_COLOR = { improving: 'text-emerald-600', declining: 'text-red-600', stable: 'text-gray-500' };
const MAGNITUDE_LABELS = { significant: '显著', moderate: '中等' };

function scoreBarColor(score) {
  if (score >= 80) return 'bg-emerald-500';
  if (score >= 60) return 'bg-amber-500';
  return 'bg-red-500';
}

function Spinner() {
  return (
    <div className="flex items-center justify-center py-12">
      <RefreshCw className="h-6 w-6 animate-spin text-gray-400" />
      <span className="ml-2 text-sm text-gray-500">AI 分析中...</span>
    </div>
  );
}

function AIButton({ onClick, loading, disabled, label, icon: Icon }) {
  return (
    <button
      onClick={onClick}
      disabled={loading || disabled}
      className="inline-flex items-center gap-2 rounded-lg bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:from-violet-700 hover:to-indigo-700 disabled:opacity-50"
    >
      {loading ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Icon className="h-4 w-4" />}
      {label}
    </button>
  );
}

function DeliveryTab({ stats }) {
  const cards = [
    { label: '积压事项', value: stats.backlog_count, icon: ClipboardList, color: 'text-indigo-600 bg-indigo-50' },
    { label: '进行中', value: stats.in_progress_count, icon: Activity, color: 'text-blue-600 bg-blue-50' },
    { label: '已完成', value: stats.done_count, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
    { label: '待验证', value: stats.validation_pending_count, icon: Gauge, color: 'text-amber-600 bg-amber-50' },
    { label: '验证失败', value: stats.validation_failure_count, icon: AlertTriangle, color: 'text-red-600 bg-red-50' },
    { label: '发布风险', value: stats.release_risk_count, icon: ShieldAlert, color: 'text-orange-600 bg-orange-50' },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {cards.map((card) => (
          <div key={card.label} className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm text-gray-500">{card.label}</p>
                <p className="mt-2 text-3xl font-semibold text-gray-800">{card.value}</p>
              </div>
              <div className={`flex h-11 w-11 items-center justify-center rounded-lg ${card.color}`}>
                <card.icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        ))}
      </div>
      <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
        <h2 className="font-semibold text-gray-800">闭环健康度</h2>
        <div className="mt-4 grid gap-4 lg:grid-cols-3">
          <div className="rounded-lg bg-gray-50 p-4">
            <div className="text-sm text-gray-500">流动效率</div>
            <div className="mt-2 text-sm text-gray-700">进行中事项越少、已完成事项越多，说明计划切分更稳定。</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-4">
            <div className="text-sm text-gray-500">验证质量</div>
            <div className="mt-2 text-sm text-gray-700">验证失败会回流为 Bug 事项，避免发布记录和问题脱节。</div>
          </div>
          <div className="rounded-lg bg-gray-50 p-4">
            <div className="text-sm text-gray-500">发布风险</div>
            <div className="mt-2 text-sm text-gray-700">发布项风险会汇总到发布记录，作为上线前检查依据。</div>
          </div>
        </div>
      </div>
    </div>
  );
}

function DimensionCard({ dim }) {
  const Icon = STATUS_ICONS[dim.status] || CheckCircle2;
  const statusLabel = STATUS_LABELS[dim.status] || STATUS_LABELS.critical;

  return (
    <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <span className="font-medium text-gray-700">{dim.name}</span>
        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${statusBadge[dim.status] || ''}`}>
          <Icon className="h-3 w-3" />
          {statusLabel}
        </span>
      </div>
      <div className="mt-3 h-2 rounded-full bg-gray-100">
        <div
          className={`h-2 rounded-full ${scoreBarColor(dim.score)}`}
          style={{ width: `${dim.score}%` }}
        />
      </div>
      <p className="mt-2 text-2xl font-semibold text-gray-800">{dim.score}</p>
      <ul className="mt-2 space-y-1">
        {(dim.factors || []).map((f, i) => (
          <li key={i} className="text-xs text-gray-500">- {f}</li>
        ))}
      </ul>
    </div>
  );
}

function HealthConcernsStrengths({ healthScore }) {
  const hasConcerns = healthScore.top_concerns?.length > 0;
  const hasStrengths = healthScore.top_strengths?.length > 0;
  if (!hasConcerns && !hasStrengths) return null;

  return (
    <div className="grid gap-4 md:grid-cols-2">
      {hasConcerns && (
        <div className="rounded-lg border border-red-100 bg-red-50 p-4">
          <h4 className="text-sm font-medium text-red-800">关注点</h4>
          <ul className="mt-2 space-y-1">
            {healthScore.top_concerns.map((c, i) => <li key={i} className="text-sm text-red-700">- {c}</li>)}
          </ul>
        </div>
      )}
      {hasStrengths && (
        <div className="rounded-lg border border-emerald-100 bg-emerald-50 p-4">
          <h4 className="text-sm font-medium text-emerald-800">优势</h4>
          <ul className="mt-2 space-y-1">
            {healthScore.top_strengths.map((s, i) => <li key={i} className="text-sm text-emerald-700">- {s}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

function HealthResult({ healthScore }) {
  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-gray-100 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-4">
          <div className="flex h-20 w-20 items-center justify-center rounded-full bg-gradient-to-br from-indigo-500 to-violet-600 text-3xl font-bold text-white">
            {healthScore.overall_score ?? '--'}
          </div>
          <div>
            <h3 className="text-lg font-semibold text-gray-800">项目健康评分</h3>
            <p className="text-sm text-gray-500">{healthScore.recommendation}</p>
          </div>
        </div>
      </div>
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {(healthScore.dimensions || []).map((dim) => <DimensionCard key={dim.name} dim={dim} />)}
      </div>
      <HealthConcernsStrengths healthScore={healthScore} />
    </div>
  );
}

function HealthTab({ loading, healthScore, onLoad, disabled }) {
  return (
    <div className="space-y-4">
      <AIButton onClick={onLoad} loading={loading} disabled={disabled} label="生成健康评分" icon={Target} />
      {loading && <Spinner />}
      {healthScore && !loading && <HealthResult healthScore={healthScore} />}
    </div>
  );
}

function RiskItem({ risk }) {
  return (
    <div className={`rounded-lg border p-4 ${severityColors[risk.severity] || 'border-gray-200 bg-white'}`}>
      <div className="flex items-center justify-between">
        <h4 className="font-medium">{risk.title}</h4>
        <div className="flex items-center gap-2">
          <span className={`rounded px-2 py-0.5 text-xs font-medium ${TREND_STYLE[risk.trend] || TREND_STYLE.stable}`}>
            {TREND_LABELS[risk.trend] || TREND_LABELS.stable}
          </span>
          <span className="text-xs text-gray-500">{TIME_LABELS[risk.time_sensitivity] || '持续观察'}</span>
        </div>
      </div>
      <p className="mt-2 text-sm">{risk.description}</p>
      {risk.evidence?.length > 0 && (
        <div className="mt-2">
          <span className="text-xs font-medium text-gray-500">证据：</span>
          <ul className="mt-1">
            {risk.evidence.map((e, i) => <li key={i} className="text-xs text-gray-600">- {e}</li>)}
          </ul>
        </div>
      )}
      {risk.suggested_action && (
        <p className="mt-2 text-sm font-medium">
          <Sparkles className="mr-1 inline h-3 w-3" />
          {risk.suggested_action}
        </p>
      )}
    </div>
  );
}

function RiskTab({ loading, risks, onLoad, disabled }) {
  return (
    <div className="space-y-4">
      <AIButton onClick={onLoad} loading={loading} disabled={disabled} label="主动风险扫描" icon={ShieldAlert} />
      {loading && <Spinner />}
      {risks && !loading && (
        <div className="space-y-4">
          <div className="flex items-center gap-4 rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
            <span className="text-sm text-gray-500">风险等级：</span>
            <span className={`rounded-full px-3 py-1 text-sm font-medium ${RISK_LEVEL_STYLE[risks.overall_risk_level] || RISK_LEVEL_STYLE.low}`}>
              {RISK_LEVEL_LABELS[risks.overall_risk_level] || RISK_LEVEL_LABELS.low}
            </span>
            <span className="text-sm text-gray-500">风险数量：{risks.risk_count || 0}</span>
            {risks.critical_count > 0 && (
              <span className="text-sm font-medium text-red-600">严重风险：{risks.critical_count}</span>
            )}
          </div>
          <div className="space-y-3">
            {(risks.risks || []).map((risk, idx) => <RiskItem key={idx} risk={risk} />)}
          </div>
        </div>
      )}
    </div>
  );
}

function InsightItem({ item }) {
  return (
    <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={`rounded px-2 py-0.5 text-xs font-medium ${severityColors[item.severity] || ''}`}>
            {SEVERITY_LABELS[item.severity] || SEVERITY_LABELS.low}
          </span>
          <span className="rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600">{item.category}</span>
        </div>
      </div>
      <h4 className="mt-2 font-medium text-gray-800">{item.title}</h4>
      <p className="mt-1 text-sm text-gray-600">{item.description}</p>
      {item.correlation && (
        <p className="mt-2 text-xs text-indigo-600">
          <Brain className="mr-1 inline h-3 w-3" />关联：{item.correlation}
        </p>
      )}
      {item.recommended_action && (
        <p className="mt-2 rounded bg-gray-50 p-2 text-sm">
          <Zap className="mr-1 inline h-3 w-3 text-amber-500" />
          {item.recommended_action}
        </p>
      )}
    </div>
  );
}

function InsightTab({ loading, insights, onLoad, disabled }) {
  return (
    <div className="space-y-4">
      <AIButton onClick={onLoad} loading={loading} disabled={disabled} label="跨域关联分析" icon={Brain} />
      {loading && <Spinner />}
      {insights && !loading && (
        <div className="space-y-4">
          {insights.summary && (
            <div className="rounded-lg border border-indigo-100 bg-indigo-50 p-4">
              <p className="text-sm font-medium text-indigo-800">{insights.summary}</p>
            </div>
          )}
          <div className="space-y-3">
            {(insights.insights || []).map((item, idx) => <InsightItem key={idx} item={item} />)}
          </div>
        </div>
      )}
    </div>
  );
}

function MomentumIcon({ momentum }) {
  const Icon = trendIcon[momentum] || Minus;
  return <Icon className={`h-5 w-5 ${MOMENTUM_ICON_COLOR[momentum] || MOMENTUM_ICON_COLOR.stable}`} />;
}

function TrendItem({ t }) {
  const Icon = trendIcon[t.direction] || Minus;

  return (
    <div className="rounded-lg border border-gray-100 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <h4 className="font-medium text-gray-800">{t.metric}</h4>
        <div className="flex items-center gap-2">
          <Icon className={`h-4 w-4 ${DIRECTION_ICON_COLOR[t.direction] || DIRECTION_ICON_COLOR.stable}`} />
          <span className={`rounded px-2 py-0.5 text-xs font-medium ${DIRECTION_BADGE_STYLE[t.direction] || DIRECTION_BADGE_STYLE.stable}`}>
            {DIRECTION_LABELS[t.direction] || DIRECTION_LABELS.stable}
            {t.magnitude !== 'slight' && ` (${MAGNITUDE_LABELS[t.magnitude] || '中等'})`}
          </span>
        </div>
      </div>
      {t.data_points && <p className="mt-2 text-sm text-gray-600">{t.data_points}</p>}
      {t.root_cause_hypothesis && (
        <p className="mt-1 text-xs text-indigo-600">根因假设：{t.root_cause_hypothesis}</p>
      )}
      {t.recommendation && (
        <p className="mt-2 rounded bg-gray-50 p-2 text-sm">
          <Sparkles className="mr-1 inline h-3 w-3" />
          {t.recommendation}
        </p>
      )}
    </div>
  );
}

function TrendTab({ loading, trends, onLoad, disabled }) {
  return (
    <div className="space-y-4">
      <AIButton onClick={onLoad} loading={loading} disabled={disabled} label="趋势分析" icon={BarChart3} />
      {loading && <Spinner />}
      {trends && !loading && (
        <div className="space-y-4">
          {trends.summary && (
            <div className="rounded-lg border border-gray-100 bg-white p-4 shadow-sm">
              <div className="flex items-center gap-2">
                <MomentumIcon momentum={trends.overall_momentum} />
                <span className="font-medium text-gray-800">{trends.summary}</span>
              </div>
            </div>
          )}
          <div className="space-y-3">
            {(trends.trends || []).map((t, idx) => <TrendItem key={idx} t={t} />)}
          </div>
        </div>
      )}
    </div>
  );
}

export default function Insights() {
  const [stats, setStats] = useState(defaultStats);
  const [projects, setProjects] = useState([]);
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [healthScore, setHealthScore] = useState(null);
  const [risks, setRisks] = useState(null);
  const [insights, setInsights] = useState(null);
  const [trends, setTrends] = useState(null);
  const [loading, setLoading] = useState({});
  const [activeTab, setActiveTab] = useState('delivery');

  useEffect(() => {
    const load = async () => {
      try {
        const res = await insightsApi.delivery();
        setStats({ ...defaultStats, ...res.data });
      } catch {
        setStats({
          backlog_count: 8, in_progress_count: 5, done_count: 12,
          validation_pending_count: 3, validation_failure_count: 1, release_risk_count: 2,
        });
      }
      try {
        const projRes = await projectsApi.list();
        if (projRes.data?.length) {
          setProjects(projRes.data);
          setSelectedProjectId(projRes.data[0].id);
        }
      } catch { /* use empty */ }
    };
    load();
  }, []);

  const runAI = useCallback(async (key, fn) => {
    setLoading((p) => ({ ...p, [key]: true }));
    try { await fn(); } catch { /* silent */ }
    setLoading((p) => ({ ...p, [key]: false }));
  }, []);

  const loadHealthScore = () => runAI('health', async () => {
    const res = await aiApi.healthScore({ project_id: selectedProjectId });
    setHealthScore(res.data?.data || null);
  });

  const loadRiskScan = () => runAI('risk', async () => {
    const res = await aiApi.riskScan({ project_id: selectedProjectId });
    setRisks(res.data?.data || null);
  });

  const loadInsights = () => runAI('insight', async () => {
    const res = await aiApi.crossDomainInsight({ project_id: selectedProjectId });
    setInsights(res.data?.data || null);
  });

  const loadTrends = () => runAI('trend', async () => {
    const res = await aiApi.trendAnalysis({ project_id: selectedProjectId });
    setTrends(res.data?.data || null);
  });

  const tabs = [
    { key: 'delivery', label: '交付洞察', icon: ClipboardList },
    { key: 'health', label: '健康评分', icon: Target },
    { key: 'risk', label: '风险扫描', icon: ShieldAlert },
    { key: 'insight', label: '跨域洞察', icon: Brain },
    { key: 'trend', label: '趋势分析', icon: BarChart3 },
  ];

  const tabContent = {
    delivery: <DeliveryTab stats={stats} />,
    health: <HealthTab loading={loading.health} healthScore={healthScore} onLoad={loadHealthScore} disabled={!selectedProjectId} />,
    risk: <RiskTab loading={loading.risk} risks={risks} onLoad={loadRiskScan} disabled={!selectedProjectId} />,
    insight: <InsightTab loading={loading.insight} insights={insights} onLoad={loadInsights} disabled={!selectedProjectId} />,
    trend: <TrendTab loading={loading.trend} trends={trends} onLoad={loadTrends} disabled={!selectedProjectId} />,
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-gray-800">智能洞察</h1>
          <p className="mt-1 text-sm text-gray-500">AI 驱动的研发闭环分析与跨域推理</p>
        </div>
        {projects.length > 0 && (
          <select
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="rounded-lg border border-gray-200 px-3 py-2 text-sm"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        )}
      </div>

      <div className="flex gap-2 border-b border-gray-200 pb-2">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={`inline-flex items-center gap-1.5 rounded-t-lg px-4 py-2 text-sm font-medium transition ${
              activeTab === tab.key
                ? 'border-b-2 border-indigo-600 text-indigo-700'
                : 'text-gray-500 hover:text-gray-700'
            }`}
          >
            <tab.icon className="h-4 w-4" />
            {tab.label}
          </button>
        ))}
      </div>

      {tabContent[activeTab]}
    </div>
  );
}

/**
 * CSVImport — Import work items from CSV files with column mapping.
 */
import { useState, useRef, useEffect, type ChangeEvent, type RefObject } from 'react';
import { Upload, FileText, CheckCircle2, AlertTriangle, Download, ArrowRight } from 'lucide-react';
import { importExportApi, projectsApi } from '../api/client';

type Project = { id: string | number; name: string };

const validFields: { value: string; label: string }[] = [
  { value: '', label: '— 跳过 —' },
  { value: 'title', label: '标题 (title)' },
  { value: 'description', label: '描述 (description)' },
  { value: 'type', label: '类型 (type)' },
  { value: 'status', label: '状态 (status)' },
  { value: 'priority', label: '优先级 (priority)' },
  { value: 'acceptance_criteria', label: '验收标准' },
  { value: 'due_date', label: '截止日期' },
  { value: 'start_date', label: '开始日期' },
  { value: 'original_estimate', label: '原始估算' },
  { value: 'remaining_estimate', label: '剩余估算' },
  { value: 'tags', label: '标签' },
];

type CsvPreview = {
  filename: string;
  total_rows: number;
  columns: string[];
  errors: string[];
  preview_rows: Record<string, string>[];
};

type ImportResult = { created: number; skipped: number; total_rows: number; errors: string[] };

function apiDetail(err: unknown): string | undefined {
  return (err as { response?: { data?: { detail?: string } } }).response?.data?.detail;
}

export default function CSVImport() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<CsvPreview | null>(null);
  const [columnMapping, setColumnMapping] = useState<Record<string, string>>({});
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [step, setStep] = useState(1); // 1: select, 2: preview, 3: result
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    projectsApi.list().then(r => setProjects(r.data)).catch(() => { /* keep empty */ });
  }, []);

  const handleFileSelect = async (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setFile(f);
    setLoading(true);
    try {
      const res = await importExportApi.csvPreview(f);
      setPreview(res.data);
      // Auto-suggest mappings
      const mapping: Record<string, string> = {};
      const fieldKeywords: Record<string, string[]> = {
        title: ['title', '标题', 'name', '名称', 'summary'],
        description: ['description', '描述', 'desc', 'detail'],
        type: ['type', '类型', 'issue_type'],
        status: ['status', '状态'],
        priority: ['priority', '优先级', 'severity'],
      };
      for (const col of res.data.columns) {
        for (const [field, keywords] of Object.entries(fieldKeywords)) {
          if (keywords.includes(col.toLowerCase().trim())) {
            mapping[col] = field;
            break;
          }
        }
      }
      setColumnMapping(mapping);
      setStep(2);
    } catch (err) {
      alert(apiDetail(err) || '文件解析失败');
    } finally {
      setLoading(false);
    }
  };

  const handleImport = async () => {
    if (!selectedProject) { alert('请选择项目'); return; }
    if (!file) { alert('请选择文件'); return; }
    if (!Object.values(columnMapping).includes('title')) { alert('必须映射标题列'); return; }
    setLoading(true);
    try {
      const res = await importExportApi.csvImport(file, {
        project_id: selectedProject,
        column_mapping: columnMapping,
        default_type: 'task',
        default_priority: 'medium',
        default_status: 'needs_triage',
      });
      setImportResult(res.data);
      setStep(3);
    } catch (err) {
      alert(apiDetail(err) || '导入失败');
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadTemplate = async () => {
    if (!selectedProject) { alert('请先选择项目'); return; }
    try {
      const res = await importExportApi.csvTemplate(selectedProject);
      const blob = new Blob([res.data], { type: 'text/csv' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = 'import_template.csv'; a.click();
      URL.revokeObjectURL(url);
    } catch {
      alert('下载模板失败');
    }
  };

  const reset = () => { setFile(null); setPreview(null); setColumnMapping({}); setImportResult(null); setStep(1); };

  return (
    <div className="max-w-4xl mx-auto">
      <h1 className="text-2xl font-bold text-gray-800 mb-2">CSV 导入</h1>
      <p className="text-sm text-gray-500 mb-6">从 CSV 文件批量导入工作项</p>

      <StepIndicator step={step} />

      <div className="mb-6">
        <label className="block text-sm font-medium text-gray-700 mb-1">目标项目 *</label>
        <select value={selectedProject} onChange={e => setSelectedProject(e.target.value)}
          className="px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white">
          <option value="">选择项目...</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button onClick={handleDownloadTemplate} className="ml-3 inline-flex items-center gap-1 text-sm text-indigo-600 hover:text-indigo-700">
          <Download className="w-3.5 h-3.5" /> 下载模板
        </button>
      </div>

      {step === 1 && <UploadStep loading={loading} fileInputRef={fileInputRef} onFileSelect={handleFileSelect} />}
      {step === 2 && <MappingStep preview={preview} columnMapping={columnMapping} setColumnMapping={setColumnMapping} loading={loading} onImport={handleImport} onReset={reset} />}
      {step === 3 && <ResultStep importResult={importResult} onReset={reset} />}
    </div>
  );
}

function StepIndicator({ step }: { step: number }) {
  const labels = ['选择文件', '映射列', '导入结果'];
  return (
    <div className="flex items-center gap-2 mb-8">
      {[1, 2, 3].map(s => (
        <div key={s} className="flex items-center gap-2">
          <div className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-medium ${s <= step ? 'bg-indigo-600 text-white' : 'bg-gray-200 text-gray-500'}`}>{s}</div>
          <span className={`text-sm ${s <= step ? 'text-gray-800' : 'text-gray-400'}`}>{labels[s - 1]}</span>
          {s < 3 && <ArrowRight className="w-4 h-4 text-gray-300 mx-2" />}
        </div>
      ))}
    </div>
  );
}

function UploadStep({ loading, fileInputRef, onFileSelect }: {
  loading: boolean;
  fileInputRef: RefObject<HTMLInputElement | null>;
  onFileSelect: (e: ChangeEvent<HTMLInputElement>) => void;
}) {
  return (
    <div className="bg-white border-2 border-dashed border-gray-200 rounded-xl p-12 text-center hover:border-indigo-300 transition-colors cursor-pointer"
      onClick={() => fileInputRef.current?.click()}>
      <Upload className="w-12 h-12 text-gray-300 mx-auto mb-4" />
      <p className="text-gray-600 mb-1">点击或拖拽上传 CSV 文件</p>
      <p className="text-sm text-gray-400">支持 .csv 和 .tsv 格式</p>
      <input ref={fileInputRef} type="file" accept=".csv,.tsv" onChange={onFileSelect} className="hidden" />
      {loading && <div className="mt-4 text-sm text-indigo-600">解析中...</div>}
    </div>
  );
}

function MappingStep({ preview, columnMapping, setColumnMapping, loading, onImport, onReset }: {
  preview: CsvPreview | null;
  columnMapping: Record<string, string>;
  setColumnMapping: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  loading: boolean;
  onImport: () => void;
  onReset: () => void;
}) {
  if (!preview) return null;
  return (
    <div className="space-y-6">
      <div className="bg-white border border-gray-200 rounded-xl p-6 shadow-sm">
        <div className="flex items-center gap-2 mb-4">
          <FileText className="w-5 h-5 text-indigo-500" />
          <span className="font-medium">{preview.filename}</span>
          <span className="text-sm text-gray-400">({preview.total_rows} 行)</span>
        </div>
        {preview.errors.length > 0 && (
          <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg">
            {preview.errors.map((err, i) => <p key={i} className="text-sm text-red-600 flex items-center gap-1"><AlertTriangle className="w-3.5 h-3.5" />{err}</p>)}
          </div>
        )}
        <h3 className="text-sm font-semibold text-gray-700 mb-3">列映射</h3>
        <div className="space-y-2">
          {preview.columns.map(col => (
            <div key={col} className="flex items-center gap-3">
              <span className="w-40 text-sm text-gray-600 truncate font-mono">{col}</span>
              <ArrowRight className="w-3.5 h-3.5 text-gray-300 shrink-0" />
              <select value={columnMapping[col] || ''} onChange={e => setColumnMapping({ ...columnMapping, [col]: e.target.value })}
                className="flex-1 px-3 py-1.5 border border-gray-200 rounded-lg text-sm bg-white">
                {validFields.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}
              </select>
            </div>
          ))}
        </div>
      </div>

      {preview.preview_rows.length > 0 && (
        <div className="bg-white border border-gray-200 rounded-xl p-6 shadow-sm">
          <h3 className="text-sm font-semibold text-gray-700 mb-3">数据预览（前 5 行）</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr>{preview.columns.map(c => <th key={c} className="px-3 py-2 text-left text-xs font-semibold text-gray-500 border-b">{c}</th>)}</tr></thead>
              <tbody>{preview.preview_rows.map((row, i) => <tr key={i} className="border-b border-gray-50">{preview.columns.map(c => <td key={c} className="px-3 py-2 text-gray-600 truncate max-w-[200px]">{row[c] || ''}</td>)}</tr>)}</tbody>
            </table>
          </div>
        </div>
      )}

      <div className="flex gap-3">
        <button onClick={onImport} disabled={loading} className="px-6 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 text-sm font-medium disabled:opacity-50">
          {loading ? '导入中...' : '开始导入'}
        </button>
        <button onClick={onReset} className="px-4 py-2 bg-gray-100 text-gray-600 rounded-lg hover:bg-gray-200 text-sm">重新选择</button>
      </div>
    </div>
  );
}

function ResultStep({ importResult, onReset }: { importResult: ImportResult | null; onReset: () => void }) {
  if (!importResult) return null;
  return (
    <div className="bg-white border border-gray-200 rounded-xl p-8 shadow-sm text-center">
      <CheckCircle2 className="w-16 h-16 text-green-500 mx-auto mb-4" />
      <h2 className="text-xl font-bold text-gray-800 mb-2">导入完成</h2>
      <div className="flex justify-center gap-8 my-6">
        <div><div className="text-3xl font-bold text-green-600">{importResult.created}</div><div className="text-sm text-gray-500">成功创建</div></div>
        <div><div className="text-3xl font-bold text-amber-500">{importResult.skipped}</div><div className="text-sm text-gray-500">已跳过</div></div>
        <div><div className="text-3xl font-bold text-gray-400">{importResult.total_rows}</div><div className="text-sm text-gray-500">总行数</div></div>
      </div>
      {importResult.errors.length > 0 && (
        <div className="mt-4 text-left p-4 bg-red-50 border border-red-200 rounded-lg max-h-40 overflow-y-auto">
          {importResult.errors.map((err, i) => <p key={i} className="text-xs text-red-600">{err}</p>)}
        </div>
      )}
      <button onClick={onReset} className="mt-6 px-6 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 text-sm font-medium">继续导入</button>
    </div>
  );
}

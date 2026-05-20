import { useState, useRef, useCallback } from 'react';
import { Upload, File, X, Download, Trash2, FileText, Image, FileArchive, AlertCircle } from 'lucide-react';
import { attachmentsApi } from '../api/client';

const FILE_ICONS = {
  'image/': Image,
  'application/pdf': FileText,
  'application/zip': FileArchive,
  'application/x-': FileArchive,
};

function getFileIcon(mimeType) {
  if (!mimeType) return File;
  for (const [key, Icon] of Object.entries(FILE_ICONS)) {
    if (mimeType.startsWith(key)) return Icon;
  }
  return File;
}

function formatSize(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  let size = bytes;
  while (size >= 1024 && i < units.length - 1) {
    size /= 1024;
    i++;
  }
  return `${size.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export default function FileUploader({ entityType, entityId, files = [], onUpload, onDelete }) {
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState(null);
  const inputRef = useRef(null);

  const handleFiles = useCallback(async (fileList) => {
    if (!fileList?.length) return;
    setUploading(true);
    setError(null);

    for (const file of fileList) {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('entity_type', entityType);
      formData.append('entity_id', String(entityId));
      formData.append('filename', file.name);

      try {
        const res = await attachmentsApi.upload(formData);
        onUpload?.(res.data);
      } catch {
        setError(`${file.name} 上传失败`);
      }
    }
    setUploading(false);
  }, [entityType, entityId, onUpload]);

  const handleDrag = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  }, []);

  const handleDrop = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    handleFiles(e.dataTransfer.files);
  }, [handleFiles]);

  const handlePaste = useCallback((e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const files = [];
    for (const item of items) {
      if (item.kind === 'file') {
        files.push(item.getAsFile());
      }
    }
    if (files.length) handleFiles(files);
  }, [handleFiles]);

  const handleDownload = async (file) => {
    try {
      const res = await attachmentsApi.download(file.id);
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = file.filename || file.name || 'download';
      a.click();
      URL.revokeObjectURL(url);
    } catch { /* */ }
  };

  const handleDeleteFile = async (file) => {
    try {
      await attachmentsApi.delete(file.id);
      onDelete?.(file.id);
    } catch { /* */ }
  };

  return (
    <div
      className="space-y-3"
      onDragEnter={handleDrag}
      onDragLeave={handleDrag}
      onDragOver={handleDrag}
      onDrop={handleDrop}
      onPaste={handlePaste}
    >
      {/* Drop zone */}
      <div
        className={`rounded-lg border-2 border-dashed p-6 text-center transition-colors cursor-pointer ${
          dragActive
            ? 'border-indigo-400 bg-indigo-50'
            : 'border-gray-200 hover:border-gray-300 bg-gray-50'
        }`}
        onClick={() => inputRef.current?.click()}
      >
        <Upload className={`w-8 h-8 mx-auto mb-2 ${dragActive ? 'text-indigo-500' : 'text-gray-400'}`} />
        <p className="text-sm text-gray-600">
          {uploading ? '上传中...' : '拖拽文件到此处，或点击选择文件'}
        </p>
        <p className="mt-1 text-xs text-gray-400">支持粘贴截图上传</p>
        <input
          ref={inputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
          <AlertCircle className="w-4 h-4 shrink-0" />
          {error}
          <button onClick={() => setError(null)} className="ml-auto text-red-400 hover:text-red-600">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* File list */}
      {files.length > 0 && (
        <div className="space-y-2">
          {files.map((file) => {
            const FileIcon = getFileIcon(file.mime_type || file.content_type);
            return (
              <div key={file.id} className="flex items-center gap-3 rounded-lg border border-gray-100 bg-white p-3">
                <FileIcon className="w-5 h-5 text-gray-400 shrink-0" />
                <div className="flex-1 min-w-0">
                  <p className="text-sm text-gray-800 truncate">{file.filename || file.name}</p>
                  <p className="text-xs text-gray-400">{formatSize(file.size)}</p>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => handleDownload(file)}
                    className="rounded p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
                  >
                    <Download className="w-4 h-4" />
                  </button>
                  <button
                    onClick={() => handleDeleteFile(file)}
                    className="rounded p-1.5 text-gray-400 hover:bg-red-50 hover:text-red-500"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

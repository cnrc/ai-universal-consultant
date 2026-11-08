import { useState, useRef } from 'react';
import { Upload, X, FileText, Loader2 } from 'lucide-react';
import { cn } from '@/shared/lib/utils';
import {
  ACCEPT_ATTRIBUTE,
  FORMATS_LABEL,
  MAX_FILE_SIZE_MB,
  splitSupportedFiles,
  type RejectedFile,
} from '../lib/upload-formats';

interface UploadZoneProps {
  onUpload?: (files: File[]) => void;
  /** Файлы неподдерживаемого формата или размера (не передаются в onUpload). */
  onReject?: (rejected: RejectedFile[]) => void;
  isUploading?: boolean;
}

export function UploadZone({ onUpload, onReject, isUploading = false }: UploadZoneProps) {
  const [isDragging, setIsDragging] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleDragEnter = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  };

  // Атрибут accept не ограничивает перетаскивание, поэтому фильтруем сами.
  const acceptFiles = (incoming: File[]) => {
    const { accepted, rejected } = splitSupportedFiles(incoming);
    if (rejected.length > 0) onReject?.(rejected);
    if (accepted.length === 0) return;
    setFiles(accepted);
    onUpload?.(accepted);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    if (!isUploading) {
      acceptFiles(Array.from(e.dataTransfer.files));
    }
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && !isUploading) {
      acceptFiles(Array.from(e.target.files));
    }
    // Позволяет выбрать тот же файл повторно после ошибки.
    e.target.value = '';
  };

  const removeFile = (index: number) => {
    if (!isUploading) {
      setFiles((prev) => prev.filter((_, i) => i !== index));
    }
  };

  const handleUpload = () => {
    if (files.length > 0 && onUpload) {
      onUpload(files);
    }
  };

  const formatFileSize = (bytes: number) => {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
  };

  return (
    <div className="space-y-4">
      <div
        onDragEnter={handleDragEnter}
        onDragOver={handleDragEnter}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={cn(
          'border-2 border-dashed rounded-lg p-8 text-center transition-colors',
          isUploading && 'opacity-50 cursor-not-allowed pointer-events-none',
          isDragging
            ? 'border-primary bg-primary/5'
            : 'border-muted hover:border-primary/50 hover:bg-muted/20',
          !isUploading && 'cursor-pointer'
        )}
        onClick={() => !isUploading && fileInputRef.current?.click()}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept={ACCEPT_ATTRIBUTE}
          onChange={handleFileSelect}
          className="hidden"
          disabled={isUploading}
        />
        {isUploading ? (
          <Loader2 className="w-10 h-10 text-primary mx-auto mb-3 animate-spin" />
        ) : (
          <Upload className="w-10 h-10 text-muted-foreground mx-auto mb-3" />
        )}
        <p className="font-medium">
          {isUploading ? 'Загрузка...' : 'Перетащите файлы сюда'}
        </p>
        <p className="text-sm text-muted-foreground">
          {isUploading ? 'Пожалуйста, подождите...' : 'или выберите вручную'}
        </p>
        <p className="text-xs text-muted-foreground mt-2">
          {FORMATS_LABEL} · до {MAX_FILE_SIZE_MB} МБ на файл
        </p>
      </div>

      {files.length > 0 && (
        <div className="space-y-2">
          <p className="text-sm font-medium">Выбрано {files.length} файлов</p>
          {files.map((file, index) => (
            <div
              key={index}
              className="flex items-center justify-between p-2 rounded-lg border bg-muted/20"
            >
              <div className="flex items-center gap-2">
                <FileText className="w-4 h-4 text-muted-foreground" />
                <span className="text-sm">{file.name}</span>
                <span className="text-xs text-muted-foreground">
                  ({formatFileSize(file.size)})
                </span>
              </div>
              <button
                onClick={() => removeFile(index)}
                className="p-1 rounded hover:bg-muted transition-colors disabled:opacity-50"
                disabled={isUploading}
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          ))}
          <button
            onClick={handleUpload}
            disabled={isUploading || files.length === 0}
            className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
          >
            {isUploading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                Загрузка...
              </>
            ) : (
              `Загрузить ${files.length} файл${files.length > 1 ? 'ов' : ''}`
            )}
          </button>
        </div>
      )}
    </div>
  );
}
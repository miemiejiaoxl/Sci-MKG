import { useEffect, useState, useRef, DragEvent } from 'react'
import { Link } from 'react-router-dom'
import { Upload } from 'lucide-react'
import api from '../api/client'

interface Batch {
  id: number
  name: string
  tag?: string
  status: string
  priority: number
  source_type: string
  total_files: number
  processed_files: number
  skipped_files: number
  failed_files: number
  created_at: string | null
}

const statusColors: Record<string, string> = {
  queued: 'bg-yellow-100 text-yellow-700',
  processing: 'bg-blue-100 text-blue-700',
  completed: 'bg-green-100 text-green-700',
  completed_with_errors: 'bg-amber-100 text-amber-700',
  failed: 'bg-red-100 text-red-700',
}

const statusLabels: Record<string, string> = {
  queued: '排队中',
  processing: '处理中',
  completed: '成功',
  completed_with_errors: '完成',
  failed: '失败',
}

export default function BatchesPage() {
  const [batches, setBatches] = useState<Batch[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [uploading, setUploading] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [tag, setTag] = useState('')
  const [sourceMode, setSourceMode] = useState<'upload' | 'server_path'>('upload')
  const [serverPath, setServerPath] = useState('')
  const fileInput = useRef<HTMLInputElement>(null)
  const pageSize = 20

  const load = async (p = page) => {
    try {
      const { data } = await api.get('/batches', { params: { page: p, page_size: pageSize } })
      setBatches(data.items)
      setTotal(data.total)
    } catch (e) {
      console.error('Failed to load batches', e)
    }
  }

  useEffect(() => { load() }, [page])

  const handleFiles = (files: FileList | File[]) => {
    const arr = Array.from(files).filter(f =>
      /\.(pdf|doc|docx|ppt|pptx)$/i.test(f.name)
    )
    setSelectedFiles(prev => [...prev, ...arr])
  }

  const handleDrop = (e: DragEvent) => {
    e.preventDefault()
    setDragOver(false)
    if (e.dataTransfer.files.length) {
      handleFiles(e.dataTransfer.files)
    }
  }

  const handleUpload = async () => {
    if (sourceMode === 'upload' && !selectedFiles.length) return
    if (sourceMode === 'server_path' && !serverPath.trim()) return
    setUploading(true)
    const form = new FormData()
    form.append('source_type', sourceMode)
    form.append('name', sourceMode === 'server_path'
      ? `路径导入 ${serverPath.split(/[/\\]/).pop()}`
      : `上传 ${new Date().toLocaleString()}`)
    if (tag.trim()) form.append('tag', tag.trim())
    if (sourceMode === 'server_path') {
      form.append('source_path', serverPath.trim())
    } else {
      for (const f of selectedFiles) form.append('files', f)
    }
    try {
      await api.post('/batches', form)
      setSelectedFiles([])
      setServerPath('')
      setTag('')
      load()
    } catch (e: any) {
      alert(e.response?.data?.detail || '创建批次失败')
    } finally {
      setUploading(false)
    }
  }

  const removeFile = (idx: number) => {
    setSelectedFiles(prev => prev.filter((_, i) => i !== idx))
  }

  const totalPages = Math.ceil(total / pageSize)
  const totalFileSize = selectedFiles.reduce((sum, f) => sum + f.size, 0)

  return (
    <div className="p-6 h-full flex flex-col">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h2 className="text-lg font-semibold text-gray-900">批次处理</h2>
          <p className="text-xs text-gray-400 mt-0.5">共 {total} 个批次</p>
        </div>
      </div>

      {/* Source mode switcher */}
      <div className="flex gap-1 bg-gray-100 rounded-lg p-0.5 mb-4 w-fit">
        <button
          onClick={() => setSourceMode('upload')}
          className={`px-3 py-1.5 text-xs rounded-md transition-all ${
            sourceMode === 'upload' ? 'bg-white shadow text-gray-900' : 'text-gray-500'
          }`}
        >
          浏览器上传
        </button>
        <button
          onClick={() => setSourceMode('server_path')}
          className={`px-3 py-1.5 text-xs rounded-md transition-all ${
            sourceMode === 'server_path' ? 'bg-white shadow text-gray-900' : 'text-gray-500'
          }`}
        >
          服务器路径
        </button>
      </div>

      {sourceMode === 'server_path' ? (
        <div className="mb-4 bg-white rounded-xl border border-gray-200 p-4">
          <p className="text-sm text-gray-600 mb-3">
            指定服务器上的文件夹路径（必须在配置的 data 目录内），系统将自动扫描其中的 PDF/DOC/PPTX 文件。
          </p>
          <div className="flex gap-2 items-end">
            <div className="flex-1">
              <label className="text-xs text-gray-500 mb-1 block">文件夹路径</label>
              <input
                value={serverPath}
                onChange={e => setServerPath(e.target.value)}
                placeholder="例如: data/my_papers"
                className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
            <div>
              <label className="text-xs text-gray-500 mb-1 block">标签（可选）</label>
              <input
                value={tag}
                onChange={e => setTag(e.target.value)}
                placeholder="标签"
                className="w-32 px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
            <button
              onClick={handleUpload}
              disabled={uploading || !serverPath.trim()}
              className="px-4 py-2 bg-indigo-600 text-white text-sm rounded-lg hover:bg-indigo-700 disabled:opacity-50"
            >
              {uploading ? '处理中...' : '开始处理'}
            </button>
          </div>
        </div>
      ) : (
      <>
      {/* Upload zone */}
      <div
        onDragOver={e => { e.preventDefault(); setDragOver(true) }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        className={`mb-4 border-2 border-dashed rounded-xl p-6 text-center transition-colors ${
          dragOver
            ? 'border-indigo-400 bg-indigo-50'
            : 'border-gray-200 bg-white hover:border-gray-300'
        }`}
      >
        <Upload size={32} className="mx-auto mb-2 text-gray-300" strokeWidth={1.5} />
        <p className="text-sm text-gray-600 mb-2">
          拖拽文件到此处，或
          <button
            onClick={() => fileInput.current?.click()}
            className="text-indigo-600 hover:text-indigo-800 font-medium mx-1"
          >
            点击选择
          </button>
        </p>
        <p className="text-xs text-gray-400">支持 PDF、DOC、DOCX、PPT、PPTX（建议单次不超过 50 个文件）</p>
        <input
          ref={fileInput}
          type="file"
          multiple
          accept=".pdf,.doc,.docx,.ppt,.pptx"
          className="hidden"
          onChange={e => e.target.files && handleFiles(e.target.files)}
        />
      </div>

      {/* Selected files */}
      {selectedFiles.length > 0 && (
        <div className="mb-4 bg-white rounded-lg border border-gray-200 p-3">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-gray-500">
              已选择 {selectedFiles.length} 个文件 ({(totalFileSize / 1024 / 1024).toFixed(1)} MB)
            </span>
            <div className="flex gap-2 items-center">
              <input
                value={tag}
                onChange={e => setTag(e.target.value)}
                placeholder="标签（可选，方便后续查找）"
                className="px-2 py-1 text-xs border border-gray-200 rounded w-44"
              />
              <button
                onClick={() => setSelectedFiles([])}
                className="px-3 py-1 text-xs text-gray-500 hover:text-gray-700"
              >
                清空
              </button>
              <button
                onClick={handleUpload}
                disabled={uploading}
                className="px-4 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700 disabled:opacity-50"
              >
                {uploading ? '上传中...' : '开始上传'}
              </button>
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
            {selectedFiles.map((f, i) => (
              <span key={i} className="inline-flex items-center gap-1 px-2 py-0.5 bg-gray-100 rounded text-xs text-gray-600">
                {f.name}
                <button onClick={() => removeFile(i)} className="text-gray-400 hover:text-red-500">&times;</button>
              </span>
            ))}
          </div>
        </div>
      )}
      </>
      )}

      {/* Batch table */}
      <div className="flex-1 overflow-auto">
        <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-600 sticky top-0">
              <tr>
                <th className="px-4 py-2.5 text-left text-xs font-medium">ID</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">名称</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">标签</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">状态</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">进度</th>
                <th className="px-4 py-2.5 text-right text-xs font-medium">文件数</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">创建时间</th>
                <th className="px-4 py-2.5 text-right text-xs font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {batches.map((b) => {
                const progress = b.total_files > 0
                  ? Math.round(((b.processed_files + b.skipped_files + b.failed_files) / b.total_files) * 100)
                  : 0
                return (
                  <tr key={b.id} className="hover:bg-gray-50">
                    <td className="px-4 py-2.5">
                      <Link to={`/batches/${b.id}`} className="text-indigo-600 hover:underline font-medium">
                        #{b.id}
                      </Link>
                    </td>
                    <td className="px-4 py-2.5">{b.name}</td>
                    <td className="px-4 py-2.5">
                      {b.tag && (
                        <span className="px-1.5 py-0.5 bg-indigo-50 text-indigo-700 text-xs rounded">
                          {b.tag}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${statusColors[b.status] || 'bg-gray-100 text-gray-600'}`}>
                        {statusLabels[b.status] || b.status}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 w-36">
                      <div className="flex items-center gap-2">
                        <div className="flex-1 h-1.5 bg-gray-100 rounded-full overflow-hidden">
                          <div
                            className={`h-full rounded-full transition-all ${
                              b.status === 'completed' ? 'bg-green-500' :
                              b.status === 'completed_with_errors' ? 'bg-amber-500' :
                              b.status === 'failed' ? 'bg-red-500' :
                              'bg-indigo-500'
                            }`}
                            style={{ width: `${progress}%` }}
                          />
                        </div>
                        <span className="text-xs text-gray-400 w-8">{progress}%</span>
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-right text-xs text-gray-500">
                      {b.processed_files + b.skipped_files}/{b.total_files}
                      {b.failed_files > 0 && (
                        <span className="text-red-500 ml-1">({b.failed_files}失败)</span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-gray-400">
                      {b.created_at?.slice(0, 16).replace('T', ' ')}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <div className="flex items-center justify-end gap-1.5">
                        {(b.status === 'failed' || b.status === 'completed_with_errors' || b.status === 'partial') && (
                          <button
                            onClick={async () => {
                              await api.post(`/batches/${b.id}/retry`)
                              load()
                            }}
                            className="px-2 py-0.5 text-xs bg-amber-50 text-amber-700 border border-amber-200 rounded hover:bg-amber-100 transition-colors"
                          >
                            重新处理
                          </button>
                        )}
                        {['failed', 'completed_with_errors', 'partial', 'processing'].includes(b.status) && (
                          <button
                            onClick={async () => {
                              if (!confirm('结束此批次？将清除失败记录，状态变为"已完成"。')) return
                              try {
                                await api.post(`/batches/${b.id}/finalize`)
                                load()
                              } catch (e: any) {
                                alert(e?.response?.data?.detail || '操作失败')
                              }
                            }}
                            className="px-2 py-0.5 text-xs bg-green-50 text-green-700 border border-green-200 rounded hover:bg-green-100 transition-colors"
                          >
                            结束
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
              {batches.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-gray-400">
                    暂无批次，上传文件开始处理
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-center gap-2 mt-4">
          <button
            onClick={() => setPage(p => Math.max(1, p - 1))}
            disabled={page === 1}
            className="px-3 py-1 text-xs border border-gray-200 rounded disabled:opacity-40"
          >
            上一页
          </button>
          <span className="text-xs text-gray-500">{page} / {totalPages}</span>
          <button
            onClick={() => setPage(p => Math.min(totalPages, p + 1))}
            disabled={page === totalPages}
            className="px-3 py-1 text-xs border border-gray-200 rounded disabled:opacity-40"
          >
            下一页
          </button>
        </div>
      )}
    </div>
  )
}

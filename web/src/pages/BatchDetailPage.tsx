import { useEffect, useState, useRef } from 'react'
import { useParams, Link, useNavigate } from 'react-router-dom'
import api from '../api/client'

interface BatchFile {
  id: number
  file_id: number | null
  filename: string
  status: string
  error_message: string | null
}

interface BatchDetail {
  id: number
  name: string
  status: string
  total_files: number
  processed_files: number
  skipped_files: number
  failed_files: number
  files: BatchFile[]
  created_at: string | null
}

const fileStatusColors: Record<string, string> = {
  pending: 'text-yellow-600',
  processed: 'text-green-600',
  skipped: 'text-gray-500',
  failed: 'text-red-600',
}

export default function BatchDetailPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const [batch, setBatch] = useState<BatchDetail | null>(null)
  const wsRef = useRef<WebSocket | null>(null)

  const load = async () => {
    const { data } = await api.get(`/batches/${id}`)
    setBatch(data)
  }

  useEffect(() => {
    load()
    const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/batches/${id}`)
    ws.onmessage = () => load()
    wsRef.current = ws
    return () => ws.close()
  }, [id])

  const handleDelete = async () => {
    if (!confirm('Delete this batch?')) return
    await api.delete(`/batches/${id}`)
    nav('/batches')
  }

  if (!batch) return <div className="p-6 text-gray-500">Loading...</div>

  const progress = batch.total_files
    ? Math.round(((batch.processed_files + batch.skipped_files + batch.failed_files) / batch.total_files) * 100)
    : 0

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-6">
        <div>
          <Link to="/batches" className="text-sm text-blue-600 hover:underline">Batches</Link>
          <h2 className="text-xl font-semibold text-gray-900 mt-1">{batch.name}</h2>
        </div>
        <button
          onClick={handleDelete}
          className="px-3 py-1.5 bg-red-600 text-white text-sm rounded-md hover:bg-red-700"
        >
          Delete
        </button>
      </div>

      <div className="grid grid-cols-4 gap-4 mb-6">
        <Stat label="Status" value={batch.status} />
        <Stat label="Total" value={batch.total_files} />
        <Stat label="Processed" value={batch.processed_files || 0} />
        <Stat label="Failed" value={batch.failed_files || 0} />
      </div>

      {batch.status === 'processing' && (
        <div className="mb-6">
          <div className="w-full bg-gray-200 rounded-full h-2">
            <div className="bg-blue-600 h-2 rounded-full transition-all" style={{ width: `${progress}%` }} />
          </div>
          <p className="text-xs text-gray-500 mt-1">{progress}% complete</p>
        </div>
      )}

      <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-600">
            <tr>
              <th className="px-4 py-3 text-left">Filename</th>
              <th className="px-4 py-3 text-left">Status</th>
              <th className="px-4 py-3 text-left">File ID</th>
              <th className="px-4 py-3 text-left">Error</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {batch.files.map((f) => (
              <tr key={f.id} className="hover:bg-gray-50">
                <td className="px-4 py-3">{f.filename}</td>
                <td className={`px-4 py-3 font-medium ${fileStatusColors[f.status] || ''}`}>{f.status}</td>
                <td className="px-4 py-3">
                  {f.file_id ? (
                    <Link to={`/files/${f.file_id}`} className="text-blue-600 hover:underline">{f.file_id}</Link>
                  ) : '-'}
                </td>
                <td className="px-4 py-3 text-gray-500 text-xs">{f.error_message || '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="bg-white p-4 rounded-lg border border-gray-200">
      <p className="text-xs text-gray-500">{label}</p>
      <p className="text-lg font-semibold text-gray-900 mt-1">{value}</p>
    </div>
  )
}

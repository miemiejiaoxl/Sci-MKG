import { useEffect, useState, useRef } from 'react'
import { Link } from 'react-router-dom'
import api from '../api/client'

interface Batch {
  id: number
  name: string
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
  queued: 'bg-yellow-100 text-yellow-800',
  processing: 'bg-blue-100 text-blue-800',
  completed: 'bg-green-100 text-green-800',
  failed: 'bg-red-100 text-red-800',
}

export default function BatchesPage() {
  const [batches, setBatches] = useState<Batch[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [uploading, setUploading] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)

  const load = async (p = page) => {
    const { data } = await api.get('/batches', { params: { page: p, page_size: 20 } })
    setBatches(data.items)
    setTotal(data.total)
  }

  useEffect(() => { load() }, [page])

  const handleUpload = async () => {
    const files = fileInput.current?.files
    if (!files?.length) return
    setUploading(true)
    const form = new FormData()
    for (const f of files) form.append('files', f)
    form.append('name', `Upload ${new Date().toLocaleString()}`)
    try {
      await api.post('/batches', form)
      load()
    } finally {
      setUploading(false)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-6">
        <h2 className="text-xl font-semibold text-gray-900">Batches</h2>
        <div className="flex gap-2 items-center">
          <input
            ref={fileInput}
            type="file"
            multiple
            accept=".pdf,.doc,.docx,.ppt,.pptx"
            className="text-sm"
          />
          <button
            onClick={handleUpload}
            disabled={uploading}
            className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700 disabled:opacity-50"
          >
            {uploading ? 'Uploading...' : 'Upload'}
          </button>
        </div>
      </div>

      <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-600">
            <tr>
              <th className="px-4 py-3 text-left">ID</th>
              <th className="px-4 py-3 text-left">Name</th>
              <th className="px-4 py-3 text-left">Status</th>
              <th className="px-4 py-3 text-right">Files</th>
              <th className="px-4 py-3 text-right">Processed</th>
              <th className="px-4 py-3 text-right">Skipped</th>
              <th className="px-4 py-3 text-right">Failed</th>
              <th className="px-4 py-3 text-left">Created</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {batches.map((b) => (
              <tr key={b.id} className="hover:bg-gray-50">
                <td className="px-4 py-3">
                  <Link to={`/batches/${b.id}`} className="text-blue-600 hover:underline">{b.id}</Link>
                </td>
                <td className="px-4 py-3">{b.name}</td>
                <td className="px-4 py-3">
                  <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${statusColors[b.status] || 'bg-gray-100 text-gray-800'}`}>
                    {b.status}
                  </span>
                </td>
                <td className="px-4 py-3 text-right">{b.total_files}</td>
                <td className="px-4 py-3 text-right">{b.processed_files || 0}</td>
                <td className="px-4 py-3 text-right">{b.skipped_files || 0}</td>
                <td className="px-4 py-3 text-right">{b.failed_files || 0}</td>
                <td className="px-4 py-3 text-gray-500">{b.created_at?.slice(0, 19).replace('T', ' ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {total > 20 && (
        <div className="flex gap-2 mt-4 justify-center">
          <button
            onClick={() => setPage(p => Math.max(1, p - 1))}
            disabled={page <= 1}
            className="px-3 py-1 border rounded text-sm disabled:opacity-50"
          >
            Prev
          </button>
          <span className="px-3 py-1 text-sm text-gray-600">
            Page {page} of {Math.ceil(total / 20)}
          </span>
          <button
            onClick={() => setPage(p => p + 1)}
            disabled={page >= Math.ceil(total / 20)}
            className="px-3 py-1 border rounded text-sm disabled:opacity-50"
          >
            Next
          </button>
        </div>
      )}
    </div>
  )
}

import { useEffect, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize from 'rehype-sanitize'
import api from '../api/client'

interface FileMeta {
  id: number
  name: string
  original_file_format: string
  literature_type: string
  identifier_doi: string | null
  access_count: number
  created_at: string | null
}

export default function FileDetailPage() {
  const { id } = useParams()
  const [file, setFile] = useState<FileMeta | null>(null)
  const [markdown, setMarkdown] = useState<string | null>(null)
  const [tab, setTab] = useState<'preview' | 'meta'>('preview')

  useEffect(() => {
    api.get(`/files/${id}`).then(r => setFile(r.data))
    api.get(`/files/${id}/preview`).then(async r => {
      const res = await fetch(r.data.url)
      setMarkdown(await res.text())
    }).catch(() => setMarkdown(null))
  }, [id])

  if (!file) return <div className="p-6 text-gray-500">Loading...</div>

  return (
    <div className="p-6">
      <Link to="/batches" className="text-sm text-blue-600 hover:underline">Back</Link>
      <h2 className="text-xl font-semibold text-gray-900 mt-1 mb-4">{file.name}</h2>

      <div className="flex gap-2 mb-4">
        <button
          onClick={() => setTab('preview')}
          className={`px-3 py-1.5 text-sm rounded-md ${tab === 'preview' ? 'bg-blue-600 text-white' : 'bg-gray-100 text-gray-700'}`}
        >
          Preview
        </button>
        <button
          onClick={() => setTab('meta')}
          className={`px-3 py-1.5 text-sm rounded-md ${tab === 'meta' ? 'bg-blue-600 text-white' : 'bg-gray-100 text-gray-700'}`}
        >
          Metadata
        </button>
      </div>

      {tab === 'preview' ? (
        <div className="bg-white p-6 rounded-lg border border-gray-200 prose max-w-none">
          {markdown ? (
            <ReactMarkdown rehypePlugins={[rehypeRaw, rehypeSanitize]}>{markdown}</ReactMarkdown>
          ) : (
            <p className="text-gray-500">No preview available</p>
          )}
        </div>
      ) : (
        <div className="bg-white p-6 rounded-lg border border-gray-200 space-y-3">
          <MetaRow label="Format" value={file.original_file_format} />
          <MetaRow label="Type" value={file.literature_type} />
          <MetaRow label="DOI" value={file.identifier_doi || '-'} />
          <MetaRow label="Access count" value={file.access_count} />
          <MetaRow label="Created" value={file.created_at?.slice(0, 19).replace('T', ' ') || '-'} />
        </div>
      )}
    </div>
  )
}

function MetaRow({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex">
      <span className="w-32 text-sm text-gray-500">{label}</span>
      <span className="text-sm text-gray-900">{value}</span>
    </div>
  )
}

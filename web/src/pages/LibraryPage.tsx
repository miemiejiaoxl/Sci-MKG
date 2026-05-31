import { useState, useEffect } from 'react'
import { useParams, useNavigate, Link } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize from 'rehype-sanitize'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import { FileText, Download, ArrowLeft, Hash, Calendar, Eye, Tag } from 'lucide-react'
import api from '../api/client'

interface LibraryItem {
  id: number
  name: string
  original_file_format: string
  literature_type: string
  identifier_doi: string | null
  importance_tag: number
  access_count: number
  created_at: string | null
}

export function LibraryPage() {
  const [items, setItems] = useState<LibraryItem[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const pageSize = 20

  const load = async () => {
    try {
      const { data } = await api.get('/library', {
        params: { page, page_size: pageSize, search: search || undefined },
      })
      setItems(data.items)
      setTotal(data.total)
    } catch (e) {
      console.error('Failed to load library', e)
    }
  }

  useEffect(() => { load() }, [page, search])

  const totalPages = Math.ceil(total / pageSize)

  const handleSearch = () => {
    setPage(1)
    setSearch(searchInput)
  }

  return (
    <div className="p-6 h-full flex flex-col">
      <div className="flex items-center justify-between mb-4">
        <div>
          <h2 className="text-lg font-semibold text-gray-900">文献库</h2>
          <p className="text-xs text-gray-400 mt-0.5">共 {total} 篇已处理文献</p>
        </div>
        <div className="flex gap-2">
          <input
            value={searchInput}
            onChange={e => setSearchInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSearch()}
            placeholder="搜索文献..."
            className="px-3 py-1.5 border border-gray-200 rounded-lg text-sm w-56 focus:outline-none focus:border-indigo-400"
          />
          <button
            onClick={handleSearch}
            className="px-3 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700"
          >
            搜索
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto">
        <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-gray-600 sticky top-0">
              <tr>
                <th className="px-4 py-2.5 text-left text-xs font-medium">文件名</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">格式</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">类型</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">DOI</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">访问</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium">时间</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {items.map(item => (
                <tr key={item.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2.5">
                    <Link
                      to={`/library/${item.id}`}
                      className="text-indigo-600 hover:text-indigo-800 hover:underline"
                    >
                      {item.name}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-gray-500">{item.original_file_format}</td>
                  <td className="px-4 py-2.5 text-xs text-gray-500">{item.literature_type}</td>
                  <td className="px-4 py-2.5 text-xs text-gray-400">{item.identifier_doi || '-'}</td>
                  <td className="px-4 py-2.5 text-xs text-gray-400">{item.access_count}</td>
                  <td className="px-4 py-2.5 text-xs text-gray-400">
                    {item.created_at ? new Date(item.created_at).toLocaleDateString() : '-'}
                  </td>
                </tr>
              ))}
              {items.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-gray-400">
                    暂无已处理的文献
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

export function LibraryDetailPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const [item, setItem] = useState<any>(null)
  const [mdContent, setMdContent] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setLoading(true)
    api.get(`/library/${id}`).then(async ({ data }) => {
      setItem(data)
      if (data.md_download_url) {
        try {
          const res = await fetch(data.md_download_url)
          const text = await res.text()
          setMdContent(text)
        } catch {
          setMdContent('(无法加载 Markdown 内容)')
        }
      }
      setLoading(false)
    }).catch(() => nav('/library'))
  }, [id])

  if (loading || !item) {
    return (
      <div className="p-6 h-full animate-pulse">
        <div className="h-4 w-20 bg-gray-200 rounded mb-4" />
        <div className="h-6 w-96 bg-gray-200 rounded mb-6" />
        <div className="grid grid-cols-4 gap-4 mb-8">
          {[1,2,3,4].map(i => <div key={i} className="h-16 bg-gray-100 rounded-lg" />)}
        </div>
        <div className="space-y-3">
          {[1,2,3,4,5].map(i => <div key={i} className="h-4 bg-gray-100 rounded w-full" />)}
        </div>
      </div>
    )
  }

  const metaFields = [
    { icon: FileText, label: '格式', value: item.original_file_format },
    { icon: Tag, label: '类型', value: item.literature_type || '-' },
    { icon: Hash, label: 'DOI', value: item.identifier_doi || '-' },
    { icon: Eye, label: '访问', value: item.access_count ?? 0 },
    { icon: Calendar, label: '创建', value: item.created_at ? new Date(item.created_at).toLocaleDateString() : '-' },
  ]

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Header with metadata */}
      <div className="px-6 pt-4 pb-4 border-b border-gray-200 bg-white shrink-0">
        <button
          onClick={() => nav('/library')}
          className="flex items-center gap-1 text-xs text-gray-400 hover:text-gray-600 mb-2 transition-colors duration-200"
        >
          <ArrowLeft size={12} />
          返回文献库
        </button>
        <div className="flex items-start justify-between">
          <div className="flex-1 min-w-0">
            <h2 className="text-lg font-semibold text-gray-900 truncate">{item.name}</h2>
            {item.identifier_isbn && (
              <p className="text-xs text-gray-400 mt-0.5">ISBN: {item.identifier_isbn}</p>
            )}
          </div>
          <div className="flex gap-2 shrink-0 ml-4">
            {item.md_download_url && (
              <a
                href={item.md_download_url}
                target="_blank"
                rel="noopener"
                className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-100 text-gray-700 text-xs rounded-lg hover:bg-gray-200 transition-colors duration-200"
              >
                <Download size={13} />
                MD
              </a>
            )}
            {item.pdf_download_url && (
              <a
                href={item.pdf_download_url}
                target="_blank"
                rel="noopener"
                className="flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700 transition-colors duration-200"
              >
                <Download size={13} />
                PDF
              </a>
            )}
          </div>
        </div>

        {/* Metadata bar */}
        <div className="flex flex-wrap gap-4 mt-3">
          {metaFields.map(f => (
            <div key={f.label} className="flex items-center gap-1.5 text-xs text-gray-500">
              <f.icon size={13} strokeWidth={1.5} className="text-gray-400" />
              <span className="text-gray-400">{f.label}:</span>
              <span className="text-gray-700 tabular-nums">{f.value}</span>
            </div>
          ))}
        </div>

        {item.batch_info && (
          <div className="mt-2 text-xs text-gray-400">
            来源: 批次 #{item.batch_info.batch_id} ({item.batch_info.status})
          </div>
        )}
      </div>

      {/* Markdown content */}
      <div className="flex-1 overflow-auto">
        <div className="p-6 max-w-4xl mx-auto">
          {mdContent ? (
            <div className="prose prose-sm max-w-none">
              <ReactMarkdown
                remarkPlugins={[remarkMath]}
                rehypePlugins={[rehypeRaw, rehypeSanitize, rehypeKatex]}
              >
                {mdContent}
              </ReactMarkdown>
            </div>
          ) : (
            <div className="text-gray-400 text-sm text-center py-12">
              暂无 Markdown 内容
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

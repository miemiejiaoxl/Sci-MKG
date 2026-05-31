import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../api/client'

interface Project {
  id: number
  name: string
  description: string | null
  status: string
  node_count: number
  edge_count: number
  language: string
  created_at: string | null
}

const statusColors: Record<string, string> = {
  created: 'bg-gray-100 text-gray-600',
  building: 'bg-blue-100 text-blue-700',
  ready: 'bg-green-100 text-green-700',
  failed: 'bg-red-100 text-red-700',
}

const LANGUAGES = [
  { value: 'Chinese', label: '中文' },
  { value: 'English', label: 'English' },
  { value: 'Chinese+English', label: '中英双语' },
]

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [showCreate, setShowCreate] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [language, setLanguage] = useState('English')

  const load = async () => {
    try {
      const { data } = await api.get('/projects')
      setProjects(data.items)
    } catch (e) {
      console.error('Failed to load projects', e)
    }
  }

  useEffect(() => { load() }, [])

  const handleCreate = async () => {
    if (!name.trim()) return
    await api.post('/projects', { name, description: desc || undefined, language })
    setName('')
    setDesc('')
    setLanguage('English')
    setShowCreate(false)
    load()
  }

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-lg font-semibold text-gray-900">知识图谱项目</h2>
          <p className="text-xs text-gray-400 mt-0.5">{projects.length} 个项目</p>
        </div>
        <button
          onClick={() => setShowCreate(true)}
          className="px-4 py-2 bg-indigo-600 text-white text-sm rounded-lg hover:bg-indigo-700"
        >
          新建项目
        </button>
      </div>

      {showCreate && (
        <div className="bg-white p-5 rounded-xl border border-gray-200 mb-6 space-y-3">
          <input
            value={name}
            onChange={e => setName(e.target.value)}
            placeholder="项目名称"
            className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:border-indigo-400"
          />
          <textarea
            value={desc}
            onChange={e => setDesc(e.target.value)}
            placeholder="描述（可选）"
            rows={2}
            className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:border-indigo-400"
          />
          <div>
            <label className="text-xs text-gray-500 mb-1 block">语言</label>
            <select
              value={language}
              onChange={e => setLanguage(e.target.value)}
              className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm bg-white focus:outline-none focus:border-indigo-400"
            >
              {LANGUAGES.map(l => (
                <option key={l.value} value={l.value}>{l.label}</option>
              ))}
            </select>
          </div>
          <div className="flex gap-2 pt-1">
            <button onClick={handleCreate} className="px-4 py-2 bg-indigo-600 text-white text-sm rounded-lg hover:bg-indigo-700">
              创建
            </button>
            <button onClick={() => setShowCreate(false)} className="px-4 py-2 bg-gray-100 text-gray-700 text-sm rounded-lg hover:bg-gray-200">
              取消
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {projects.map((p) => (
          <Link
            key={p.id}
            to={`/projects/${p.id}/graph`}
            className="bg-white p-5 rounded-xl border border-gray-200 hover:border-indigo-200 hover:shadow-md transition-all duration-200 outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2"
          >
            <div className="flex items-start justify-between">
              <h3 className="font-medium text-gray-900">{p.name}</h3>
              <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${statusColors[p.status] || 'bg-gray-100'}`}>
                {p.status}
              </span>
            </div>
            {p.description && <p className="text-sm text-gray-500 mt-1 line-clamp-2">{p.description}</p>}
            <div className="flex gap-4 mt-3 text-xs text-gray-400">
              <span>节点: {p.node_count}</span>
              <span>边: {p.edge_count}</span>
              <span>{p.language}</span>
            </div>
          </Link>
        ))}
        {projects.length === 0 && (
          <div className="col-span-3 text-center py-12 text-gray-400 text-sm">
            暂无项目，点击"新建项目"开始
          </div>
        )}
      </div>
    </div>
  )
}

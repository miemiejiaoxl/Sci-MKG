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
  created: 'bg-gray-100 text-gray-800',
  building: 'bg-blue-100 text-blue-800',
  ready: 'bg-green-100 text-green-800',
  failed: 'bg-red-100 text-red-800',
}

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [showCreate, setShowCreate] = useState(false)
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')

  const load = async () => {
    const { data } = await api.get('/projects')
    setProjects(data.items)
  }

  useEffect(() => { load() }, [])

  const handleCreate = async () => {
    if (!name.trim()) return
    await api.post('/projects', { name, description: desc || undefined })
    setName('')
    setDesc('')
    setShowCreate(false)
    load()
  }

  return (
    <div className="p-6">
      <div className="flex items-center justify-between mb-6">
        <h2 className="text-xl font-semibold text-gray-900">Graph Projects</h2>
        <button
          onClick={() => setShowCreate(true)}
          className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700"
        >
          New Project
        </button>
      </div>

      {showCreate && (
        <div className="bg-white p-4 rounded-lg border border-gray-200 mb-6 space-y-3">
          <input
            value={name}
            onChange={e => setName(e.target.value)}
            placeholder="Project name"
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm"
          />
          <textarea
            value={desc}
            onChange={e => setDesc(e.target.value)}
            placeholder="Description (optional)"
            rows={2}
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm"
          />
          <div className="flex gap-2">
            <button onClick={handleCreate} className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md">Create</button>
            <button onClick={() => setShowCreate(false)} className="px-4 py-2 bg-gray-100 text-gray-700 text-sm rounded-md">Cancel</button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {projects.map((p) => (
          <Link
            key={p.id}
            to={`/projects/${p.id}/graph`}
            className="bg-white p-5 rounded-lg border border-gray-200 hover:border-blue-300 transition-colors"
          >
            <div className="flex items-start justify-between">
              <h3 className="font-medium text-gray-900">{p.name}</h3>
              <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${statusColors[p.status] || 'bg-gray-100'}`}>
                {p.status}
              </span>
            </div>
            {p.description && <p className="text-sm text-gray-500 mt-1 line-clamp-2">{p.description}</p>}
            <div className="flex gap-4 mt-3 text-xs text-gray-500">
              <span>Nodes: {p.node_count}</span>
              <span>Edges: {p.edge_count}</span>
              <span>{p.language}</span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  )
}

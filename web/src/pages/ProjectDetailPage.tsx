import { useEffect, useState, useRef } from 'react'
import { useParams, useNavigate, NavLink, Routes, Route } from 'react-router-dom'
import api from '../api/client'

interface Project {
  id: number
  name: string
  description: string | null
  status: string
  node_count: number
  edge_count: number
  language: string
  entity_types: string[] | null
  llm_config: any
  embedding_config: any
  vision_config: any
  build_progress: any
  error_message: string | null
}

export default function ProjectDetailPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const [project, setProject] = useState<Project | null>(null)

  const load = async () => {
    const { data } = await api.get(`/projects/${id}`)
    setProject(data)
  }

  useEffect(() => { load() }, [id])

  if (!project) return <div className="p-6 text-gray-500">Loading...</div>

  const tabs = [
    { to: `/projects/${id}/graph`, label: 'Graph' },
    { to: `/projects/${id}/query`, label: 'Q&A' },
    { to: `/projects/${id}/sources`, label: 'Sources' },
    { to: `/projects/${id}/settings`, label: 'Settings' },
  ]

  return (
    <div className="h-full flex flex-col">
      <div className="px-6 pt-4 pb-0 border-b border-gray-200 bg-white">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-xl font-semibold text-gray-900">{project.name}</h2>
            {project.description && <p className="text-sm text-gray-500">{project.description}</p>}
          </div>
          <div className="flex gap-3 items-center text-sm text-gray-500">
            <span>Nodes: {project.node_count}</span>
            <span>Edges: {project.edge_count}</span>
            <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${
              project.status === 'ready' ? 'bg-green-100 text-green-800' :
              project.status === 'building' ? 'bg-blue-100 text-blue-800' :
              project.status === 'failed' ? 'bg-red-100 text-red-800' :
              'bg-gray-100 text-gray-800'
            }`}>
              {project.status}
            </span>
          </div>
        </div>
        <div className="flex gap-1">
          {tabs.map(t => (
            <NavLink
              key={t.to}
              to={t.to}
              className={({ isActive }) =>
                `px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
                  isActive
                    ? 'border-blue-600 text-blue-600'
                    : 'border-transparent text-gray-500 hover:text-gray-700'
                }`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-auto">
        <Routes>
          <Route path="graph" element={<GraphTab projectId={Number(id)} />} />
          <Route path="query" element={<QueryTab projectId={Number(id)} />} />
          <Route path="sources" element={<SourcesTab projectId={Number(id)} onRefresh={load} />} />
          <Route path="settings" element={<SettingsTab project={project} onRefresh={load} />} />
        </Routes>
      </div>
    </div>
  )
}

// --- Graph Tab ---
function GraphTab({ projectId }: { projectId: number }) {
  const [labels, setLabels] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [graphData, setGraphData] = useState<any>(null)
  const [selected, setSelected] = useState<string | null>(null)

  useEffect(() => {
    api.get(`/projects/${projectId}/graph/labels/popular`, { params: { limit: 50 } })
      .then(r => setLabels(r.data))
      .catch(() => {})
  }, [projectId])

  const loadGraph = async (label: string) => {
    setSelected(label)
    const { data } = await api.get(`/projects/${projectId}/graph`, { params: { label, max_depth: 3 } })
    setGraphData(data)
  }

  const handleSearch = async () => {
    if (!search.trim()) return
    const { data } = await api.get(`/projects/${projectId}/graph/labels/search`, { params: { q: search, limit: 20 } })
    setLabels(data)
  }

  return (
    <div className="p-6">
      <div className="flex gap-2 mb-4">
        <input
          value={search}
          onChange={e => setSearch(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && handleSearch()}
          placeholder="Search entities..."
          className="flex-1 px-3 py-2 border border-gray-300 rounded-md text-sm"
        />
        <button onClick={handleSearch} className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md">Search</button>
      </div>

      <div className="flex gap-2 flex-wrap mb-4">
        {labels.slice(0, 30).map(l => (
          <button
            key={l}
            onClick={() => loadGraph(l)}
            className={`px-2 py-1 text-xs rounded-md border transition-colors ${
              selected === l ? 'bg-blue-100 border-blue-300 text-blue-800' : 'bg-white border-gray-200 text-gray-700 hover:border-gray-400'
            }`}
          >
            {l}
          </button>
        ))}
      </div>

      {graphData && (
        <div className="bg-white p-4 rounded-lg border border-gray-200">
          <div className="text-sm text-gray-500 mb-2">
            Nodes: {graphData.nodes?.length || 0} | Edges: {graphData.edges?.length || 0}
            {graphData.is_truncated && <span className="text-yellow-600 ml-2">(truncated)</span>}
          </div>
          <div className="max-h-96 overflow-auto">
            <h4 className="font-medium text-sm mb-2">Nodes</h4>
            <div className="space-y-1">
              {graphData.nodes?.slice(0, 50).map((n: any, i: number) => (
                <div key={i} className="text-xs bg-gray-50 px-2 py-1 rounded">
                  <span className="font-medium">{n.id || n.labels?.[0]}</span>
                  {n.properties?.description && <span className="text-gray-500 ml-2">{n.properties.description.slice(0, 100)}</span>}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// --- Query Tab ---
function QueryTab({ projectId }: { projectId: number }) {
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState('mix')
  const [messages, setMessages] = useState<{ role: string; content: string }[]>([])
  const [loading, setLoading] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)

  const modes = ['local', 'global', 'hybrid', 'naive', 'mix']

  const handleSend = async () => {
    if (!query.trim() || loading) return
    const userMsg = query
    setQuery('')
    setMessages(prev => [...prev, { role: 'user', content: userMsg }])
    setLoading(true)

    try {
      const { data } = await api.post(`/projects/${projectId}/query`, {
        query: userMsg,
        mode,
        conversation_history: messages,
      })
      setMessages(prev => [...prev, { role: 'assistant', content: data.answer }])
    } catch (e: any) {
      setMessages(prev => [...prev, { role: 'assistant', content: `Error: ${e.response?.data?.detail || e.message}` }])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages])

  return (
    <div className="flex flex-col h-full">
      <div className="px-6 pt-4 flex gap-2">
        {modes.map(m => (
          <button
            key={m}
            onClick={() => setMode(m)}
            className={`px-3 py-1 text-xs rounded-full border ${
              mode === m ? 'bg-blue-100 border-blue-300 text-blue-800' : 'bg-white border-gray-200 text-gray-600'
            }`}
          >
            {m}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-auto px-6 py-4 space-y-4">
        {messages.map((m, i) => (
          <div key={i} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[80%] px-4 py-2 rounded-lg text-sm whitespace-pre-wrap ${
              m.role === 'user'
                ? 'bg-blue-600 text-white'
                : 'bg-white border border-gray-200 text-gray-900'
            }`}>
              {m.content}
            </div>
          </div>
        ))}
        {loading && (
          <div className="flex justify-start">
            <div className="bg-white border border-gray-200 px-4 py-2 rounded-lg text-sm text-gray-500">Thinking...</div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="px-6 pb-4 flex gap-2">
        <input
          value={query}
          onChange={e => setQuery(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && handleSend()}
          placeholder="Ask a question..."
          className="flex-1 px-3 py-2 border border-gray-300 rounded-md text-sm"
        />
        <button
          onClick={handleSend}
          disabled={loading}
          className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700 disabled:opacity-50"
        >
          Send
        </button>
      </div>
    </div>
  )
}

// --- Sources Tab ---
function SourcesTab({ projectId, onRefresh }: { projectId: number; onRefresh: () => void }) {
  const [sources, setSources] = useState<any[]>([])
  const [batchId, setBatchId] = useState('')
  const [building, setBuilding] = useState(false)

  const load = async () => {
    const { data } = await api.get(`/projects/${projectId}/sources`)
    setSources(data)
  }

  useEffect(() => { load() }, [projectId])

  const handleAddBatch = async () => {
    if (!batchId) return
    await api.post(`/projects/${projectId}/sources`, { source_type: 'batch', batch_id: Number(batchId) })
    setBatchId('')
    load()
  }

  const handleBuild = async () => {
    setBuilding(true)
    try {
      await api.post(`/projects/${projectId}/build`)
    } finally {
      setBuilding(false)
    }
  }

  const pending = sources.filter(s => s.insert_status === 'pending').length

  return (
    <div className="p-6">
      <div className="flex gap-2 mb-4">
        <input
          value={batchId}
          onChange={e => setBatchId(e.target.value)}
          placeholder="Batch ID"
          className="w-32 px-3 py-2 border border-gray-300 rounded-md text-sm"
        />
        <button onClick={handleAddBatch} className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md">Add Batch</button>
        <button
          onClick={handleBuild}
          disabled={building || pending === 0}
          className="px-4 py-2 bg-green-600 text-white text-sm rounded-md hover:bg-green-700 disabled:opacity-50 ml-auto"
        >
          {building ? 'Starting...' : `Build (${pending} pending)`}
        </button>
      </div>

      <div className="bg-white rounded-lg border border-gray-200 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-600">
            <tr>
              <th className="px-4 py-3 text-left">File</th>
              <th className="px-4 py-3 text-left">Source</th>
              <th className="px-4 py-3 text-left">Status</th>
              <th className="px-4 py-3 text-left">Error</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {sources.map(s => (
              <tr key={s.id} className="hover:bg-gray-50">
                <td className="px-4 py-3">{s.file_name || `file #${s.file_id}`}</td>
                <td className="px-4 py-3 text-gray-500">{s.source_type}{s.batch_id ? ` (batch ${s.batch_id})` : ''}</td>
                <td className="px-4 py-3">
                  <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${
                    s.insert_status === 'completed' ? 'bg-green-100 text-green-800' :
                    s.insert_status === 'failed' ? 'bg-red-100 text-red-800' :
                    s.insert_status === 'processing' ? 'bg-blue-100 text-blue-800' :
                    'bg-yellow-100 text-yellow-800'
                  }`}>
                    {s.insert_status}
                  </span>
                </td>
                <td className="px-4 py-3 text-xs text-gray-500">{s.error_message || '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// --- Settings Tab ---
function SettingsTab({ project, onRefresh }: { project: Project; onRefresh: () => void }) {
  const [name, setName] = useState(project.name)
  const [desc, setDesc] = useState(project.description || '')
  const [entityTypes, setEntityTypes] = useState(project.entity_types?.join(', ') || '')
  const [language, setLanguage] = useState(project.language || 'Chinese')
  const [saving, setSaving] = useState(false)
  const nav = useNavigate()

  const handleSave = async () => {
    setSaving(true)
    try {
      await api.put(`/projects/${project.id}`, {
        name,
        description: desc || undefined,
        entity_types: entityTypes ? entityTypes.split(',').map(s => s.trim()).filter(Boolean) : undefined,
        language,
      })
      onRefresh()
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    if (!confirm('Delete this project and all its graph data?')) return
    await api.delete(`/projects/${project.id}`)
    nav('/projects')
  }

  return (
    <div className="p-6 max-w-2xl space-y-4">
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Name</label>
        <input value={name} onChange={e => setName(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm" />
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Description</label>
        <textarea value={desc} onChange={e => setDesc(e.target.value)} rows={2} className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm" />
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Entity Types (comma separated)</label>
        <input value={entityTypes} onChange={e => setEntityTypes(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm" />
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 mb-1">Language</label>
        <input value={language} onChange={e => setLanguage(e.target.value)} className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm" />
      </div>

      <div className="flex gap-2 pt-2">
        <button
          onClick={handleSave}
          disabled={saving}
          className="px-4 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700 disabled:opacity-50"
        >
          {saving ? 'Saving...' : 'Save'}
        </button>
        <button
          onClick={handleDelete}
          className="px-4 py-2 bg-red-600 text-white text-sm rounded-md hover:bg-red-700 ml-auto"
        >
          Delete Project
        </button>
      </div>
    </div>
  )
}

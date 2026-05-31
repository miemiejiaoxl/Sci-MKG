import { useEffect, useState, useRef } from 'react'
import { useParams, useNavigate, NavLink, Routes, Route } from 'react-router-dom'
import { Network, MessageSquare, Database, Code2, Settings, Loader2 } from 'lucide-react'
import api from '../api/client'
import GraphTab from '../components/project/GraphTab'
import QueryTab from '../components/project/QueryTab'
import SourcesTab from '../components/project/SourcesTab'
import SettingsTab from '../components/project/SettingsTab'
import ApiTab from '../components/project/ApiTab'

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
  const [loadError, setLoadError] = useState<string | null>(null)
  const wsRef = useRef<WebSocket | null>(null)

  const load = async () => {
    try {
      setLoadError(null)
      const { data } = await api.get(`/projects/${id}`)
      setProject(data)
    } catch (e: any) {
      setLoadError(e?.response?.data?.detail || '加载项目失败')
    }
  }

  useEffect(() => { load() }, [id])

  // WebSocket for real-time project status updates during build
  useEffect(() => {
    const isActive = project?.status === 'building' || project?.status === 'queued'
    if (!isActive) {
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
      return
    }

    const protocol = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${protocol}://${location.host}/ws/projects/${id}/build`)
    wsRef.current = ws

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data)
        if (msg.type === 'build_completed') {
          setProject(prev => prev ? {
            ...prev,
            status: msg.status || 'ready',
            node_count: msg.node_count ?? prev.node_count,
            edge_count: msg.edge_count ?? prev.edge_count,
            error_message: msg.error_message || null,
            build_progress: { total: msg.total, completed: msg.completed, failed: msg.failed },
          } : prev)
        } else if (msg.type === 'build_status') {
          setProject(prev => prev ? { ...prev, status: msg.status } : prev)
        } else if (msg.type === 'build_progress') {
          setProject(prev => prev ? {
            ...prev,
            build_progress: { total: msg.total, completed: msg.completed, failed: msg.failed },
          } : prev)
        }
      } catch { /* ignore */ }
    }

    ws.onclose = () => {
      // If still building when WS closes, do a one-time refresh
      load()
    }

    ws.onerror = () => ws.close()

    return () => {
      ws.close()
      wsRef.current = null
    }
  }, [project?.status, id])

  if (loadError) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="text-center">
          <p className="text-red-600 text-sm mb-3">{loadError}</p>
          <button onClick={load} className="px-4 py-2 bg-indigo-600 text-white text-sm rounded-lg hover:bg-indigo-700">
            重试
          </button>
        </div>
      </div>
    )
  }

  if (!project) {
    return (
      <div className="h-full flex flex-col animate-pulse">
        <div className="px-6 pt-4 pb-3 border-b border-gray-200 bg-white">
          <div className="h-6 w-48 bg-gray-200 rounded mb-2" />
          <div className="h-4 w-72 bg-gray-100 rounded mb-4" />
          <div className="flex gap-4">
            {[1, 2, 3, 4, 5].map(i => (
              <div key={i} className="h-8 w-16 bg-gray-100 rounded" />
            ))}
          </div>
        </div>
        <div className="flex-1 bg-gray-50" />
      </div>
    )
  }

  const tabs = [
    { to: `/projects/${id}/graph`, label: '图谱', icon: Network },
    { to: `/projects/${id}/query`, label: '问答', icon: MessageSquare },
    { to: `/projects/${id}/sources`, label: '数据源', icon: Database },
    { to: `/projects/${id}/api`, label: 'API', icon: Code2 },
    { to: `/projects/${id}/settings`, label: '设置', icon: Settings },
  ]

  return (
    <div className="h-full flex flex-col">
      <div className="px-6 pt-4 pb-0 border-b border-gray-200 bg-white">
        <div className="flex items-center justify-between mb-3">
          <div>
            <h2 className="text-lg font-semibold text-gray-900">{project.name}</h2>
            {project.description && (
              <p className="text-sm text-gray-500 mt-0.5">{project.description}</p>
            )}
          </div>
          <div className="flex gap-3 items-center text-xs text-gray-500">
            <span className="tabular-nums">节点: {project.node_count}</span>
            <span className="tabular-nums">边: {project.edge_count}</span>
            <span className={`px-2 py-0.5 rounded-full font-medium inline-flex items-center gap-1 ${
              project.status === 'ready' ? 'bg-green-100 text-green-700' :
              project.status === 'building' ? 'bg-blue-100 text-blue-700' :
              project.status === 'queued' ? 'bg-yellow-100 text-yellow-700' :
              project.status === 'failed' ? 'bg-red-100 text-red-700' :
              'bg-gray-100 text-gray-600'
            }`}>
              {(project.status === 'building' || project.status === 'queued') && (
                <Loader2 size={11} className="animate-spin" />
              )}
              {project.status === 'ready' ? '已就绪' :
               project.status === 'building' ? '构建中' :
               project.status === 'queued' ? '排队中' :
               project.status === 'failed' ? '构建失败' :
               project.status === 'created' ? '待构建' : project.status}
            </span>
          </div>
        </div>
        <nav className="flex gap-1" aria-label="项目标签页">
          {tabs.map(t => (
            <NavLink
              key={t.to}
              to={t.to}
              className={({ isActive }) =>
                `flex items-center gap-1.5 px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors duration-200 outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-1 rounded-t ${
                  isActive
                    ? 'border-indigo-600 text-indigo-600'
                    : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <t.icon size={15} strokeWidth={isActive ? 2 : 1.5} />
                  {t.label}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="flex-1 overflow-hidden">
        <Routes>
          <Route path="graph" element={<GraphTab projectId={Number(id)} />} />
          <Route path="query" element={<QueryTab projectId={Number(id)} />} />
          <Route path="sources" element={<SourcesTab projectId={Number(id)} projectStatus={project.status} onRefresh={load} />} />
          <Route path="api" element={<ApiTab projectId={Number(id)} />} />
          <Route path="settings" element={<SettingsTab project={project} onRefresh={load} />} />
        </Routes>
      </div>
    </div>
  )
}

import { useEffect, useState } from 'react'
import { Zap, Brain, Ruler, Eye, Link2 } from 'lucide-react'
import api from '../api/client'

export default function SettingsPage() {
  const [settings, setSettings] = useState<any>(null)

  useEffect(() => {
    api.get('/settings').then(r => setSettings(r.data))
  }, [])

  if (!settings) {
    return (
      <div className="p-6">
        <div className="space-y-4 max-w-2xl animate-pulse">
          {[1, 2, 3, 4, 5].map(i => (
            <div key={i} className="bg-white rounded-xl border border-gray-200 p-5 h-28" />
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 overflow-auto h-full">
      <h2 className="text-lg font-semibold text-gray-900 mb-1">系统设置</h2>
      <p className="text-sm text-gray-500 mb-6">当前系统配置（只读，修改请编辑 config.yaml）</p>

      <div className="space-y-4 max-w-2xl">
        <Section title="MinerU Router" icon={<Zap size={18} className="text-amber-500" />}>
          <Row label="URL" value={settings.mineru_router_url} />
        </Section>

        <Section title="LLM 大语言模型" icon={<Brain size={18} className="text-indigo-500" />}>
          <Row label="Provider" value={settings.llm?.provider} />
          <Row label="Model" value={settings.llm?.model} />
          <Row label="Base URL" value={settings.llm?.base_url} />
        </Section>

        <Section title="Embedding 向量模型" icon={<Ruler size={18} className="text-teal-500" />}>
          <Row label="Provider" value={settings.embedding?.provider} />
          <Row label="Model" value={settings.embedding?.model} />
          <Row label="Dimensions" value={settings.embedding?.dimensions} />
        </Section>

        <Section title="Vision 视觉模型" icon={<Eye size={18} className="text-purple-500" />}>
          <Row label="Provider" value={settings.vision?.provider} />
          <Row label="Model" value={settings.vision?.model} />
        </Section>

        <Section title="LightRAG 默认配置" icon={<Link2 size={18} className="text-blue-500" />}>
          <Row label="Language" value={settings.lightrag?.language} />
          <Row label="Chunk size" value={settings.lightrag?.chunk_token_size} />
          <Row label="Entity types" value={settings.lightrag?.entity_types?.join(', ')} />
        </Section>
      </div>
    </div>
  )
}

function Section({ title, icon, children }: { title: string; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="bg-white p-5 rounded-xl border border-gray-200 transition-shadow duration-200 hover:shadow-sm">
      <h3 className="font-medium text-gray-900 mb-3 flex items-center gap-2.5">
        {icon}
        {title}
      </h3>
      <div className="space-y-2.5 pl-[30px]">{children}</div>
    </div>
  )
}

function Row({ label, value }: { label: string; value: any }) {
  return (
    <div className="flex items-baseline">
      <span className="w-28 text-sm text-gray-500 shrink-0">{label}</span>
      <span className="text-sm text-gray-900 font-mono break-all">{value ?? '-'}</span>
    </div>
  )
}

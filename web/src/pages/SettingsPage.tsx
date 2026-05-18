import { useEffect, useState } from 'react'
import api from '../api/client'

export default function SettingsPage() {
  const [settings, setSettings] = useState<any>(null)

  useEffect(() => {
    api.get('/settings').then(r => setSettings(r.data))
  }, [])

  if (!settings) return <div className="p-6 text-gray-500">Loading...</div>

  return (
    <div className="p-6">
      <h2 className="text-xl font-semibold text-gray-900 mb-6">Settings</h2>

      <div className="space-y-6 max-w-2xl">
        <Section title="MinerU Router">
          <Row label="URL" value={settings.mineru_router_url} />
        </Section>

        <Section title="LLM">
          <Row label="Provider" value={settings.llm?.provider} />
          <Row label="Model" value={settings.llm?.model} />
          <Row label="Base URL" value={settings.llm?.base_url} />
        </Section>

        <Section title="Embedding">
          <Row label="Provider" value={settings.embedding?.provider} />
          <Row label="Model" value={settings.embedding?.model} />
          <Row label="Dimensions" value={settings.embedding?.dimensions} />
        </Section>

        <Section title="Vision">
          <Row label="Provider" value={settings.vision?.provider} />
          <Row label="Model" value={settings.vision?.model} />
        </Section>

        <Section title="LightRAG Defaults">
          <Row label="Language" value={settings.lightrag?.language} />
          <Row label="Chunk size" value={settings.lightrag?.chunk_token_size} />
          <Row label="Entity types" value={settings.lightrag?.entity_types?.join(', ')} />
        </Section>
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="bg-white p-5 rounded-lg border border-gray-200">
      <h3 className="font-medium text-gray-900 mb-3">{title}</h3>
      <div className="space-y-2">{children}</div>
    </div>
  )
}

function Row({ label, value }: { label: string; value: any }) {
  return (
    <div className="flex">
      <span className="w-32 text-sm text-gray-500">{label}</span>
      <span className="text-sm text-gray-900">{value ?? '-'}</span>
    </div>
  )
}

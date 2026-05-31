import { NavLink, Outlet } from 'react-router-dom'
import { FolderKanban, BookOpen, Layers, Settings } from 'lucide-react'

const navItems = [
  { to: '/projects', label: '项目', icon: FolderKanban },
  { to: '/library', label: '文献库', icon: BookOpen },
  { to: '/batches', label: '批次处理', icon: Layers },
  { to: '/settings', label: '设置', icon: Settings },
]

export default function Layout() {
  return (
    <div className="flex h-screen bg-gray-50">
      <aside className="w-60 bg-white border-r border-gray-200/80 flex flex-col">
        <div className="px-5 py-5 border-b border-gray-100">
          <h1 className="text-lg font-bold text-gray-900 tracking-tight">Sci-MKG</h1>
          <p className="text-xs text-gray-400 mt-0.5">科学文献知识图谱平台</p>
        </div>
        <nav className="flex-1 px-3 py-4 space-y-1">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 ${
                  isActive
                    ? 'bg-indigo-50 text-indigo-700 shadow-sm shadow-indigo-100'
                    : 'text-gray-600 hover:bg-gray-50 hover:text-gray-900'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <item.icon
                    size={18}
                    strokeWidth={isActive ? 2 : 1.5}
                    className="shrink-0"
                  />
                  {item.label}
                </>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="px-5 py-3 border-t border-gray-100 text-xs text-gray-400">
          v1.0.0
        </div>
      </aside>
      <main className="flex-1 overflow-hidden flex flex-col">
        <Outlet />
      </main>
    </div>
  )
}
